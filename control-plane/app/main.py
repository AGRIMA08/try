import asyncio
import hashlib
import hmac
import json
import os
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Optional
from uuid import UUID

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request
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
    WebhookDelivery,
    engine,
    get_db,
    init_db,
    SessionLocal,
)
from app.manifests import render_manifests
from app.schemas import (
    AppLogsResponse,
    BuildCreate,
    BuildResponse,
    DeploymentCreate,
    DeploymentResponse,
    ManifestPreviewRequest,
    ManifestPreviewResponse,
    ProjectCreate,
    ProjectResponse,
    SmallAppCreate,
    SmallAppResponse,
    SmallAppUpdate,
    TeamCreate,
    TeamResponse,
    WebhookDeliveryResponse,
)
from app.runner import runner
from app.proxy import proxy_app_request

STATIC_DIR = Path(__file__).parent / "static"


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
    init_db(seed=True)
    with SessionLocal() as db:
        sample = db.query(SmallApp).first()
        if sample and sample.status != "running":
            try:
                port = runner.deploy_and_start(sample.id, sample.slug, sample.runtime, sample.code, sample.entrypoint, sample.env_vars)
                sample.port = port
                sample.status = "running"
                db.commit()
            except Exception as e:
                print(f"Notice: Could not auto-start sample app: {e}")
    yield
    runner.shutdown_all()


app = FastAPI(
    title="TeamDeploy Control Plane",
    version="0.1.0",
    description="Collaborative cloud deployment workspace API",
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
    return "<h1>TeamDeploy API is running. Visit /docs for the API reference.</h1>"


@app.get("/health")
def health():
    return {"status": "ok", "version": "0.1.0"}


# Workspaces / Teams
@app.get("/api/v1/teams", response_model=List[TeamResponse])
def list_teams(db: Session = Depends(get_db)):
    return db.query(Team).order_by(Team.created_at.desc()).all()


@app.post("/api/v1/teams", response_model=TeamResponse, status_code=201)
def create_team(payload: TeamCreate, db: Session = Depends(get_db)):
    existing = db.query(Team).filter(Team.name == payload.name).first()
    if existing:
        return existing
    team = Team(name=payload.name)
    db.add(team)
    db.commit()
    db.refresh(team)
    return team


@app.get("/api/v1/teams/{team_id}", response_model=TeamResponse)
def get_team(team_id: UUID, db: Session = Depends(get_db)):
    team = db.get(Team, team_id)
    if not team:
        raise HTTPException(404, "Workspace not found")
    return team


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

def make_slug(name: str) -> str:
    import re
    s = re.sub(r"[^\w\s-]", "", name.lower()).strip()
    return re.sub(r"[-\s]+", "-", s) or "small-app"


@app.get("/api/v1/apps", response_model=List[SmallAppResponse])
def list_small_apps(
    team_id: Optional[UUID] = Query(None),
    db: Session = Depends(get_db)
):
    query = db.query(SmallApp)
    if team_id:
        query = query.filter(SmallApp.team_id == team_id)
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
def create_small_app(payload: SmallAppCreate, db: Session = Depends(get_db)):
    team = db.get(Team, payload.team_id)
    if not team:
        team = db.query(Team).first()
        if not team:
            raise HTTPException(404, "Workspace not found")
        payload.team_id = team.id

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

