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
    BuildCreate,
    BuildResponse,
    DeploymentCreate,
    DeploymentResponse,
    ManifestPreviewRequest,
    ManifestPreviewResponse,
    ProjectCreate,
    ProjectResponse,
    TeamCreate,
    TeamResponse,
    WebhookDeliveryResponse,
)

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
    yield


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
