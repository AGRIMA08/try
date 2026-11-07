import asyncio
import hashlib
import hmac
import json
import os
import secrets
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Optional
from uuid import UUID

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.db import (
    Base,
    Build,
    Deployment,
    Membership,
    Project,
    Role,
    SmallApp,
    Team,
    User,
    UserSession,
    WebhookDelivery,
    engine,
    get_db,
    init_db,
    SessionLocal,
)
from app.manifests import render_manifests
from app.schemas import (
    AppLogsResponse,
    AuthResponse,
    BuildCreate,
    BuildResponse,
    DeploymentCreate,
    DeploymentResponse,
    InviteMemberRequest,
    LoginRequest,
    ManifestPreviewRequest,
    ManifestPreviewResponse,
    ProjectCreate,
    ProjectResponse,
    RoleEnum,
    SignUpRequest,
    SmallAppCreate,
    SmallAppResponse,
    SmallAppUpdate,
    TeamCreate,
    TeamMemberResponse,
    TeamResponse,
    UserResponse,
    WebhookDeliveryResponse,
)
from app.runner import runner
from app.proxy import proxy_app_request

STATIC_DIR = Path(__file__).parent / "static"


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 100000)
    return f"{salt.hex()}:{key.hex()}"


def verify_password(stored: str, password: str) -> bool:
    try:
        if not stored or ":" not in stored:
            return False
        salt_hex, key_hex = stored.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected_key = bytes.fromhex(key_hex)
        derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 100000)
        return hmac.compare_digest(derived, expected_key)
    except Exception:
        return False


def get_current_user_optional(
    request: Request,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db)
) -> Optional[User]:
    token = None
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split("Bearer ", 1)[1].strip()
    if not token:
        token = request.cookies.get("session_token")
    if not token:
        return None

    sess = db.query(UserSession).filter(UserSession.token == token).first()
    if not sess:
        return None
    return db.get(User, sess.user_id)


def get_current_user(
    user: Optional[User] = Depends(get_current_user_optional)
) -> User:
    if not user:
        raise HTTPException(401, "Authentication required. Please sign in or create an account.")
    return user


def make_slug(name: str) -> str:
    import re
    s = re.sub(r"[^\w\s-]", "", name.lower()).strip()
    return re.sub(r"[-\s]+", "-", s) or "workspace"


def dispatch_build_to_redis(build_id: str, project_id: str, repo_url: str, commit_sha: str) -> bool:
    try:
        from redis import Redis
        r = Redis.from_url(settings().redis_url, socket_timeout=1)
        payload = json.dumps({
            "build_id": build_id,
            "project_id": project_id,
            "repository_url": repo_url,
            "commit_sha": commit_sha
        })
        r.rpush("teamdeploy:builds", payload)
        return True
    except Exception:
        return False


async def simulate_build_pipeline(build_id: UUID, project_id: UUID, commit_sha: str):
    """Simulates build & automated staging deployment if Redis worker is not active."""
    await asyncio.sleep(2)
    with SessionLocal() as db:
        build = db.get(Build, build_id)
        if not build:
            return
        build.status = "building"
        db.commit()

    await asyncio.sleep(3)
    with SessionLocal() as db:
        build = db.get(Build, build_id)
        project = db.get(Project, project_id)
        if not build or not project:
            return
        project_slug = project.name.lower().replace(" ", "-")
        build.status = "succeeded"
        build.image_uri = f"{settings().registry_host}/{project_slug}:{commit_sha[:7]}"
        
        # Auto-create staging deployment
        deployment = Deployment(
            project_id=project_id,
            build_id=build.id,
            environment="staging",
            status="deployed",
            live_url=f"https://{project_slug}-staging.teamdeploy.cloud"
        )
        db.add(deployment)
        db.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Strict Clean Slate standard: no dummy seed data
    init_db(seed=False)
    yield
    runner.shutdown_all()


app = FastAPI(
    title="TeamDeploy Control Plane",
    version="0.1.0",
    description="Global Multi-Tenant Cloud Platform for Small Software",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/", response_class=HTMLResponse)
def index():
    index_file = STATIC_DIR / "index.html"
    if index_file.exists():
        return FileResponse(index_file)
    return "<h1>TeamDeploy Cloud is running. Visit /docs for API reference.</h1>"


@app.get("/health")
def health():
    return {"status": "ok", "version": "0.1.0", "engine": "scale-to-zero-active"}


# ============================================================================
# Multi-Tenant Authentication & Session Management
# ============================================================================

@app.post("/api/v1/auth/signup", response_model=AuthResponse, status_code=201)
def signup(payload: SignUpRequest, response: Response, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    existing_user = db.query(User).filter(User.email == email).first()
    if existing_user:
        raise HTTPException(400, "An account with this email already exists.")

    user = User(
        email=email,
        display_name=payload.full_name.strip(),
        password_hash=hash_password(payload.password)
    )
    db.add(user)
    db.flush()

    raw_slug = make_slug(payload.workspace_name)
    slug = raw_slug
    counter = 1
    while db.query(Team).filter(Team.slug == slug).first():
        slug = f"{raw_slug}-{counter}"
        counter += 1

    team = Team(
        name=payload.workspace_name.strip(),
        slug=slug,
        plan="free"
    )
    db.add(team)
    db.flush()

    membership = Membership(
        team_id=team.id,
        user_id=user.id,
        role=Role.owner
    )
    db.add(membership)

    token = secrets.token_hex(32)
    session = UserSession(token=token, user_id=user.id)
    db.add(session)
    db.commit()
    db.refresh(user)
    db.refresh(team)

    response.set_cookie(
        key="session_token",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=30 * 24 * 3600
    )

    return AuthResponse(
        token=token,
        user=UserResponse(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            created_at=user.created_at
        ),
        workspaces=[
            TeamResponse(
                id=team.id,
                name=team.name,
                slug=team.slug,
                plan=team.plan,
                created_at=team.created_at
            )
        ]
    )


@app.post("/api/v1/auth/login", response_model=AuthResponse)
def login(payload: LoginRequest, response: Response, db: Session = Depends(get_db)):
    email = payload.email.strip().lower()
    user = db.query(User).filter(User.email == email).first()
    if not user or not verify_password(user.password_hash, payload.password):
        raise HTTPException(401, "Invalid email or password.")

    token = secrets.token_hex(32)
    session = UserSession(token=token, user_id=user.id)
    db.add(session)
    db.commit()

    teams = (
        db.query(Team)
        .join(Membership, Membership.team_id == Team.id)
        .filter(Membership.user_id == user.id)
        .all()
    )

    response.set_cookie(
        key="session_token",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=30 * 24 * 3600
    )

    return AuthResponse(
        token=token,
        user=UserResponse(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            created_at=user.created_at
        ),
        workspaces=[
            TeamResponse(
                id=t.id,
                name=t.name,
                slug=t.slug,
                plan=t.plan,
                created_at=t.created_at
            )
            for t in teams
        ]
    )


@app.get("/api/v1/auth/me", response_model=AuthResponse)
def me(
    request: Request,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db)
):
    token = None
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split("Bearer ", 1)[1].strip()
    if not token:
        token = request.cookies.get("session_token")
    if not token:
        raise HTTPException(401, "Not authenticated")

    sess = db.query(UserSession).filter(UserSession.token == token).first()
    if not sess:
        raise HTTPException(401, "Session expired or invalid")

    user = db.get(User, sess.user_id)
    if not user:
        raise HTTPException(401, "User not found")

    teams = (
        db.query(Team)
        .join(Membership, Membership.team_id == Team.id)
        .filter(Membership.user_id == user.id)
        .all()
    )

    return AuthResponse(
        token=token,
        user=UserResponse(
            id=user.id,
            email=user.email,
            display_name=user.display_name,
            created_at=user.created_at
        ),
        workspaces=[
            TeamResponse(
                id=t.id,
                name=t.name,
                slug=t.slug,
                plan=t.plan,
                created_at=t.created_at
            )
            for t in teams
        ]
    )


@app.post("/api/v1/auth/logout")
def logout(
    request: Request,
    response: Response,
    authorization: Optional[str] = Header(None),
    db: Session = Depends(get_db)
):
    token = None
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split("Bearer ", 1)[1].strip()
    if not token:
        token = request.cookies.get("session_token")

    if token:
        db.query(UserSession).filter(UserSession.token == token).delete()
        db.commit()

    response.delete_cookie(key="session_token")
    return {"ok": True}


# ============================================================================
# Workspaces / Teams & Member Management
# ============================================================================

@app.get("/api/v1/teams", response_model=List[TeamResponse])
def list_teams(current_user: Optional[User] = Depends(get_current_user_optional), db: Session = Depends(get_db)):
    if current_user:
        return (
            db.query(Team)
            .join(Membership, Membership.team_id == Team.id)
            .filter(Membership.user_id == current_user.id)
            .order_by(Team.created_at.desc())
            .all()
        )
    return []


@app.post("/api/v1/teams", response_model=TeamResponse, status_code=201)
def create_team(payload: TeamCreate, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    raw_slug = make_slug(payload.name)
    slug = raw_slug
    counter = 1
    while db.query(Team).filter(Team.slug == slug).first():
        slug = f"{raw_slug}-{counter}"
        counter += 1

    team = Team(name=payload.name, slug=slug, plan="free")
    db.add(team)
    db.flush()

    membership = Membership(
        team_id=team.id,
        user_id=current_user.id,
        role=Role.owner
    )
    db.add(membership)
    db.commit()
    db.refresh(team)
    return team


@app.get("/api/v1/teams/{team_id}", response_model=TeamResponse)
def get_team(team_id: UUID, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    membership = db.query(Membership).filter(Membership.team_id == team_id, Membership.user_id == current_user.id).first()
    if not membership:
        raise HTTPException(403, "Access denied to this workspace")
    team = db.get(Team, team_id)
    if not team:
        raise HTTPException(404, "Workspace not found")
    return team


@app.get("/api/v1/teams/{team_id}/members", response_model=List[TeamMemberResponse])
def get_team_members(team_id: UUID, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    membership = db.query(Membership).filter(Membership.team_id == team_id, Membership.user_id == current_user.id).first()
    if not membership:
        raise HTTPException(403, "Access denied to this workspace")

    members = (
        db.query(Membership, User)
        .join(User, User.id == Membership.user_id)
        .filter(Membership.team_id == team_id)
        .all()
    )

    return [
        TeamMemberResponse(
            id=m.id,
            team_id=m.team_id,
            user_id=u.id,
            email=u.email,
            display_name=u.display_name,
            role=m.role.value if hasattr(m.role, "value") else str(m.role),
            created_at=m.created_at
        )
        for m, u in members
    ]


@app.post("/api/v1/teams/{team_id}/members", response_model=TeamMemberResponse, status_code=201)
def add_team_member(
    team_id: UUID,
    payload: InviteMemberRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    team = db.get(Team, team_id)
    if not team:
        raise HTTPException(404, "Workspace not found")

    caller_membership = db.query(Membership).filter(Membership.team_id == team_id, Membership.user_id == current_user.id).first()
    if not caller_membership or caller_membership.role not in [Role.owner, Role.admin]:
        raise HTTPException(403, "Only workspace owners or admins can add members")

    email = payload.email.strip().lower()
    target_user = db.query(User).filter(User.email == email).first()
    if not target_user:
        target_user = User(
            email=email,
            display_name=payload.display_name.strip(),
            password_hash=""
        )
        db.add(target_user)
        db.flush()

    existing_membership = db.query(Membership).filter(Membership.team_id == team_id, Membership.user_id == target_user.id).first()
    if existing_membership:
        raise HTTPException(400, "User is already a member of this workspace")

    new_role = Role(payload.role.value) if hasattr(payload.role, "value") else Role(payload.role)
    new_membership = Membership(
        team_id=team_id,
        user_id=target_user.id,
        role=new_role
    )
    db.add(new_membership)
    db.commit()
    db.refresh(new_membership)

    return TeamMemberResponse(
        id=new_membership.id,
        team_id=team_id,
        user_id=target_user.id,
        email=target_user.email,
        display_name=target_user.display_name,
        role=new_membership.role.value if hasattr(new_membership.role, "value") else str(new_membership.role),
        created_at=new_membership.created_at
    )



# Projects
@app.get("/api/v1/projects", response_model=List[ProjectResponse])
def list_projects(team_id: Optional[UUID] = Query(None), db: Session = Depends(get_db)):
    query = db.query(Project)
    if team_id:
        query = query.filter(Project.team_id == team_id)
    return query.order_by(Project.created_at.desc()).all()


@app.post("/api/v1/projects", response_model=ProjectResponse, status_code=201)
def create_project(payload: ProjectCreate, db: Session = Depends(get_db)):
    if not db.get(Team, payload.team_id):
        raise HTTPException(404, "Workspace not found")
    project = Project(**payload.model_dump())
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


@app.get("/api/v1/projects/{project_id}", response_model=ProjectResponse)
def get_project(project_id: UUID, db: Session = Depends(get_db)):
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Project not found")
    return project


# Builds
@app.get("/api/v1/builds", response_model=List[BuildResponse])
def list_builds(
    team_id: Optional[UUID] = Query(None),
    project_id: Optional[UUID] = Query(None),
    db: Session = Depends(get_db)
):
    query = db.query(Build)
    if project_id:
        query = query.filter(Build.project_id == project_id)
    elif team_id:
        query = query.join(Project).filter(Project.team_id == team_id)
    return query.order_by(Build.created_at.desc()).limit(50).all()


@app.post("/api/v1/projects/{project_id}/builds", response_model=BuildResponse, status_code=201)
def trigger_build(
    project_id: UUID,
    payload: BuildCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Project not found")

    commit_sha = payload.commit_sha
    if commit_sha == "HEAD":
        commit_sha = uuid.uuid4().hex[:7]

    build = Build(project_id=project.id, commit_sha=commit_sha, status="queued")
    db.add(build)
    db.commit()
    db.refresh(build)

    # Attempt Redis dispatch; fallback to background simulation
    dispatched = dispatch_build_to_redis(
        str(build.id),
        str(project.id),
        project.repository_url or "https://github.com/teamdeploy/repo",
        commit_sha
    )
    if not dispatched and settings().enable_mock_worker:
        background_tasks.add_task(simulate_build_pipeline, build.id, project.id, commit_sha)

    return build


# Deployments
@app.get("/api/v1/deployments", response_model=List[DeploymentResponse])
def list_deployments(
    team_id: Optional[UUID] = Query(None),
    project_id: Optional[UUID] = Query(None),
    db: Session = Depends(get_db)
):
    query = db.query(Deployment)
    if project_id:
        query = query.filter(Deployment.project_id == project_id)
    elif team_id:
        query = query.join(Project).filter(Project.team_id == team_id)
    return query.order_by(Deployment.created_at.desc()).limit(50).all()


@app.post("/api/v1/projects/{project_id}/deploy", response_model=DeploymentResponse, status_code=201)
def trigger_deploy(
    project_id: UUID,
    payload: DeploymentCreate,
    db: Session = Depends(get_db)
):
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Project not found")

    # Get latest successful build or the specified build
    build = db.query(Build).filter(Build.project_id == project_id).order_by(Build.created_at.desc()).first()
    if not build:
        build = Build(project_id=project_id, commit_sha=uuid.uuid4().hex[:7], status="succeeded", image_uri=f"{settings().registry_host}/{project.name}:latest")
        db.add(build)
        db.commit()
        db.refresh(build)

    project_slug = project.name.lower().replace(" ", "-")
    deployment = Deployment(
        project_id=project_id,
        build_id=build.id,
        environment=payload.environment,
        status="deployed",
        live_url=f"https://{project_slug}-{payload.environment}.teamdeploy.cloud"
    )
    db.add(deployment)
    db.commit()
    db.refresh(deployment)
    return deployment


# Manifests
@app.post("/api/v1/projects/{project_id}/manifests", response_model=ManifestPreviewResponse)
def get_manifests(
    project_id: UUID,
    payload: ManifestPreviewRequest,
    db: Session = Depends(get_db)
):
    project = db.get(Project, project_id)
    if not project:
        raise HTTPException(404, "Project not found")

    latest_build = db.query(Build).filter(
        Build.project_id == project_id,
        Build.status == "succeeded"
    ).order_by(Build.created_at.desc()).first()

    image_uri = latest_build.image_uri if latest_build else None

    rendered = render_manifests(
        project_name=project.name,
        environment=payload.environment,
        image_uri=image_uri,
        replicas=payload.replicas,
        container_port=payload.container_port,
        host_domain=payload.host_domain,
        env_vars=payload.env_vars
    )
    return rendered


# Webhooks
@app.post("/api/v1/webhooks/github", status_code=202)
async def github_webhook(
    request: Request,
    background_tasks: BackgroundTasks,
    x_github_delivery: str = Header(...),
    x_github_event: str = Header(...),
    x_hub_signature_256: Optional[str] = Header(None),
    db: Session = Depends(get_db)
):
    body = await request.body()
    expected = "sha256=" + hmac.new(settings().github_webhook_secret.encode(), body, hashlib.sha256).hexdigest()
    if not x_hub_signature_256 or not hmac.compare_digest(expected, x_hub_signature_256):
        raise HTTPException(401, "Invalid webhook signature")

    try:
        payload_data = json.loads(body)
        db.add(WebhookDelivery(delivery_id=x_github_delivery, event_type=x_github_event, payload=payload_data))
        db.commit()
    except IntegrityError:
        db.rollback()
        return {"accepted": True, "duplicate": True}

    # If push event, trigger build
    if x_github_event == "push":
        repo_data = payload_data.get("repository", {})
        repo_url = repo_data.get("clone_url") or repo_data.get("html_url")
        commit_sha = payload_data.get("after") or "HEAD"

        project = None
        if repo_url:
            project = db.query(Project).filter(Project.repository_url.ilike(f"%{repo_data.get('name')}%")).first()
        if not project:
            project = db.query(Project).first()

        if project:
            build = Build(project_id=project.id, commit_sha=commit_sha[:7], status="queued")
            db.add(build)
            db.commit()
            db.refresh(build)

            dispatched = dispatch_build_to_redis(str(build.id), str(project.id), repo_url or "", commit_sha)
            if not dispatched and settings().enable_mock_worker:
                background_tasks.add_task(simulate_build_pipeline, build.id, project.id, commit_sha)

    return {"accepted": True, "duplicate": False}


# Webhook Simulator (UI testing)
@app.post("/api/v1/webhooks/simulate", status_code=202)
def simulate_webhook(
    payload: dict,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db)
):
    project_id = payload.get("project_id")
    commit_sha = payload.get("commit_sha") or uuid.uuid4().hex[:7]
    project = db.get(Project, UUID(project_id)) if project_id else db.query(Project).first()
    if not project:
        raise HTTPException(404, "Project not found")

    build = Build(project_id=project.id, commit_sha=commit_sha, status="queued")
    db.add(build)
    db.commit()
    db.refresh(build)

    dispatched = dispatch_build_to_redis(str(build.id), str(project.id), project.repository_url or "", commit_sha)
    if not dispatched and settings().enable_mock_worker:
        background_tasks.add_task(simulate_build_pipeline, build.id, project.id, commit_sha)

    return {"simulated": True, "build_id": str(build.id), "status": "queued"}


# ============================================================================
# YC RFS: "A Cloud for Small Software" — API & Live Process Engine
# ============================================================================

@app.get("/api/v1/apps", response_model=List[SmallAppResponse])
def list_small_apps(
    team_id: Optional[UUID] = Query(None),
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    query = db.query(SmallApp)
    if team_id:
        query = query.filter(SmallApp.team_id == team_id)
    elif current_user:
        user_team_ids = [m.team_id for m in db.query(Membership).filter(Membership.user_id == current_user.id).all()]
        query = query.filter(SmallApp.team_id.in_(user_team_ids))
    else:
        return []

    apps = query.order_by(SmallApp.created_at.desc()).all()

    results = []
    for a in apps:
        is_up = runner.is_running(a.id)
        current_status = "running" if is_up else "stopped"
        if a.status != current_status:
            a.status = current_status
            db.commit()

        live_url = f"/live/{a.slug}/"
        results.append(
            SmallAppResponse(
                id=a.id,
                team_id=a.team_id,
                name=a.name,
                slug=a.slug,
                description=a.description,
                runtime=a.runtime,
                entrypoint=a.entrypoint,
                code=a.code,
                port=runner.get_port(a.id) or a.port,
                status=current_status,
                is_public=a.is_public,
                live_url=live_url,
                created_at=a.created_at
            )
        )
    return results


@app.post("/api/v1/apps", response_model=SmallAppResponse, status_code=201)
def create_small_app(
    payload: SmallAppCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    team = db.get(Team, payload.team_id)
    if not team:
        raise HTTPException(404, "Workspace not found")

    membership = db.query(Membership).filter(
        Membership.team_id == team.id,
        Membership.user_id == current_user.id
    ).first()
    if not membership:
        raise HTTPException(403, "You do not have permission to deploy in this workspace")

    raw_slug = payload.slug or make_slug(payload.name)
    slug = raw_slug
    counter = 1
    while db.query(SmallApp).filter(SmallApp.slug == slug).first():
        slug = f"{raw_slug}-{counter}"
        counter += 1

    app_id = uuid.uuid4()
    entrypoint = "main.py" if payload.runtime == "python" else "index.html"

    try:
        port = runner.deploy_and_start(
            app_id=app_id,
            slug=slug,
            runtime=payload.runtime,
            code=payload.code,
            entrypoint=entrypoint,
            env_vars=payload.env_vars
        )
        status = "running"
    except Exception as e:
        port = None
        status = "error"

    small_app = SmallApp(
        id=app_id,
        team_id=payload.team_id,
        name=payload.name,
        slug=slug,
        description=payload.description,
        runtime=payload.runtime,
        entrypoint=entrypoint,
        code=payload.code,
        port=port,
        status=status,
        is_public=payload.is_public,
        env_vars=payload.env_vars
    )
    db.add(small_app)
    db.commit()
    db.refresh(small_app)

    return SmallAppResponse(
        id=small_app.id,
        team_id=small_app.team_id,
        name=small_app.name,
        slug=small_app.slug,
        description=small_app.description,
        runtime=small_app.runtime,
        entrypoint=small_app.entrypoint,
        code=small_app.code,
        port=port,
        status=status,
        is_public=small_app.is_public,
        live_url=f"/live/{small_app.slug}/",
        created_at=small_app.created_at
    )


@app.get("/api/v1/apps/{app_id}", response_model=SmallAppResponse)
def get_small_app(app_id: UUID, db: Session = Depends(get_db)):
    app_obj = db.get(SmallApp, app_id)
    if not app_obj:
        raise HTTPException(404, "Small software not found")
    is_up = runner.is_running(app_obj.id)
    return SmallAppResponse(
        id=app_obj.id,
        team_id=app_obj.team_id,
        name=app_obj.name,
        slug=app_obj.slug,
        description=app_obj.description,
        runtime=app_obj.runtime,
        entrypoint=app_obj.entrypoint,
        code=app_obj.code,
        port=runner.get_port(app_obj.id) or app_obj.port,
        status="running" if is_up else "stopped",
        is_public=app_obj.is_public,
        live_url=f"/live/{app_obj.slug}/",
        created_at=app_obj.created_at
    )


@app.post("/api/v1/apps/{app_id}/start", response_model=SmallAppResponse)
def start_small_app(app_id: UUID, db: Session = Depends(get_db)):
    app_obj = db.get(SmallApp, app_id)
    if not app_obj:
        raise HTTPException(404, "Small software not found")

    try:
        port = runner.deploy_and_start(
            app_id=app_obj.id,
            slug=app_obj.slug,
            runtime=app_obj.runtime,
            code=app_obj.code,
            entrypoint=app_obj.entrypoint,
            env_vars=app_obj.env_vars
        )
        app_obj.port = port
        app_obj.status = "running"
        db.commit()
    except Exception as e:
        raise HTTPException(500, f"Failed to start app: {e}")

    return get_small_app(app_id, db)


@app.post("/api/v1/apps/{app_id}/stop", response_model=SmallAppResponse)
def stop_small_app(app_id: UUID, db: Session = Depends(get_db)):
    app_obj = db.get(SmallApp, app_id)
    if not app_obj:
        raise HTTPException(404, "Small software not found")

    runner.stop_app(app_id)
    app_obj.status = "stopped"
    db.commit()
    return get_small_app(app_id, db)


@app.post("/api/v1/apps/{app_id}/restart", response_model=SmallAppResponse)
def restart_small_app(app_id: UUID, db: Session = Depends(get_db)):
    stop_small_app(app_id, db)
    return start_small_app(app_id, db)


@app.get("/api/v1/apps/{app_id}/logs", response_model=AppLogsResponse)
def get_app_logs(app_id: UUID, db: Session = Depends(get_db)):
    if not db.get(SmallApp, app_id):
        raise HTTPException(404, "Small software not found")
    logs = runner.get_logs(app_id)
    return AppLogsResponse(app_id=app_id, logs=logs)


@app.delete("/api/v1/apps/{app_id}", status_code=204)
def delete_small_app(app_id: UUID, db: Session = Depends(get_db)):
    app_obj = db.get(SmallApp, app_id)
    if not app_obj:
        raise HTTPException(404, "Small software not found")
    runner.stop_app(app_id)
    db.delete(app_obj)
    db.commit()


# ============================================================================
# Reverse Proxy: Google-Doc Style Live URLs (/live/{app_slug}/...)
# Includes auto-wake on request (Scale-to-Zero)
# ============================================================================

@app.api_route("/live/{app_slug}", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"])
@app.api_route("/live/{app_slug}/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS"])
async def live_app_proxy(app_slug: str, request: Request, path: str = ""):
    with SessionLocal() as db:
        small_app = db.query(SmallApp).filter(SmallApp.slug == app_slug).first()
        if not small_app:
            raise HTTPException(404, f"Small software '{app_slug}' not found.")

        # Auto-wake scale-to-zero app
        if not runner.is_running(small_app.id):
            try:
                port = runner.deploy_and_start(
                    app_id=small_app.id,
                    slug=small_app.slug,
                    runtime=small_app.runtime,
                    code=small_app.code,
                    entrypoint=small_app.entrypoint,
                    env_vars=small_app.env_vars
                )
                small_app.port = port
                small_app.status = "running"
                db.commit()
            except Exception as e:
                raise HTTPException(500, f"Failed to wake up '{app_slug}': {e}")
        else:
            port = runner.get_port(small_app.id) or small_app.port

    if not port:
        raise HTTPException(502, f"Small software '{app_slug}' is not bound to a port.")

    return await proxy_app_request(port, path, request)

