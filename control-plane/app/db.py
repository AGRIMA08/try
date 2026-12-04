import enum
import uuid
from datetime import datetime
from sqlalchemy import DateTime, Enum, ForeignKey, JSON, String, UniqueConstraint, create_engine, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from app.config import settings


class Base(DeclarativeBase):
    pass


class IdMixin:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Role(str, enum.Enum):
    owner = "owner"
    admin = "admin"
    developer = "developer"
    collaborator = "collaborator"
    viewer = "viewer"


class Team(IdMixin, Base):
    """Multi-tenant Workspace / Organization"""
    __tablename__ = "teams"
    name: Mapped[str] = mapped_column(String(120), unique=True)
    slug: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    plan: Mapped[str] = mapped_column(String(32), default="free")


class User(IdMixin, Base):
    """Global User Account"""
    __tablename__ = "users"
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(String(255), default="")


class UserSession(IdMixin, Base):
    """Active User Session Token"""
    __tablename__ = "user_sessions"
    token: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)


class Membership(IdMixin, Base):
    """Maps Users to Workspaces with Role-Based Access"""
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("team_id", "user_id"),)
    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[Role] = mapped_column(Enum(Role), default=Role.collaborator)


class Project(IdMixin, Base):
    """Projects connected to a Team"""
    __tablename__ = "projects"
    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    repository_url: Mapped[str | None] = mapped_column(String(2048))
    default_branch: Mapped[str] = mapped_column(String(255), default="main")


class Build(IdMixin, Base):
    """Build Executions"""
    __tablename__ = "builds"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    commit_sha: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), default="queued")
    image_uri: Mapped[str | None] = mapped_column(String(2048))


class Deployment(IdMixin, Base):
    """Live Deployments"""
    __tablename__ = "deployments"
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    build_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("builds.id"))
    environment: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32), default="pending")
    live_url: Mapped[str | None] = mapped_column(String(2048))


class WebhookDelivery(IdMixin, Base):
    """Webhook Audit Log"""
    __tablename__ = "webhook_deliveries"
    delivery_id: Mapped[str] = mapped_column(String(255), unique=True)
    event_type: Mapped[str] = mapped_column(String(80))
    payload: Mapped[dict] = mapped_column(JSON)


class SmallApp(IdMixin, Base):
    """Micro-Software Running in the Cloud"""
    __tablename__ = "small_apps"
    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    slug: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    description: Mapped[str | None] = mapped_column(String(500), default="")
    runtime: Mapped[str] = mapped_column(String(32), default="python")
    entrypoint: Mapped[str] = mapped_column(String(120), default="main.py")
    code: Mapped[str] = mapped_column(String, default="")
    port: Mapped[int | None] = mapped_column(default=None)
    status: Mapped[str] = mapped_column(String(32), default="stopped")
    is_public: Mapped[bool] = mapped_column(default=True)
    env_vars: Mapped[dict] = mapped_column(JSON, default=dict)


engine = create_engine(settings().resolved_database_url(), pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db(seed: bool = False):
    """Initialize database schema without dummy seed data (Clean Slate Standard)"""
    Base.metadata.create_all(engine)
