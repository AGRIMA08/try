import enum
import uuid
from datetime import datetime
from sqlalchemy import DateTime, Enum, ForeignKey, JSON, String, UniqueConstraint, create_engine, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from app.config import settings


class Base(DeclarativeBase): pass
class IdMixin:
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
class Role(str, enum.Enum): owner="owner"; admin="admin"; developer="developer"; collaborator="collaborator"; viewer="viewer"
class Team(IdMixin, Base):
    __tablename__="teams"; name: Mapped[str]=mapped_column(String(120), unique=True)
class User(IdMixin, Base):
    __tablename__="users"; email: Mapped[str]=mapped_column(String(320), unique=True); display_name: Mapped[str]=mapped_column(String(120))
class Membership(IdMixin, Base):
    __tablename__="memberships"; __table_args__=(UniqueConstraint("team_id", "user_id"),)
    team_id: Mapped[uuid.UUID]=mapped_column(ForeignKey("teams.id", ondelete="CASCADE")); user_id: Mapped[uuid.UUID]=mapped_column(ForeignKey("users.id", ondelete="CASCADE")); role: Mapped[Role]=mapped_column(Enum(Role), default=Role.collaborator)
class Project(IdMixin, Base):
    __tablename__="projects"; team_id: Mapped[uuid.UUID]=mapped_column(ForeignKey("teams.id", ondelete="CASCADE"), index=True); name: Mapped[str]=mapped_column(String(120)); repository_url: Mapped[str|None]=mapped_column(String(2048)); default_branch: Mapped[str]=mapped_column(String(255), default="main")
class Build(IdMixin, Base):
    __tablename__="builds"; project_id: Mapped[uuid.UUID]=mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True); commit_sha: Mapped[str]=mapped_column(String(64)); status: Mapped[str]=mapped_column(String(32), default="queued"); image_uri: Mapped[str|None]=mapped_column(String(2048))
class Deployment(IdMixin, Base):
    __tablename__="deployments"; project_id: Mapped[uuid.UUID]=mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True); build_id: Mapped[uuid.UUID]=mapped_column(ForeignKey("builds.id")); environment: Mapped[str]=mapped_column(String(32)); status: Mapped[str]=mapped_column(String(32), default="pending"); live_url: Mapped[str|None]=mapped_column(String(2048))
class WebhookDelivery(IdMixin, Base):
    __tablename__="webhook_deliveries"; delivery_id: Mapped[str]=mapped_column(String(255), unique=True); event_type: Mapped[str]=mapped_column(String(80)); payload: Mapped[dict]=mapped_column(JSON)

engine=create_engine(settings().database_url, pool_pre_ping=True)
SessionLocal=sessionmaker(bind=engine, autoflush=False)
def get_db():
    db=SessionLocal()
    try: yield db
    finally: db.close()

def init_db(seed: bool = True):
    Base.metadata.create_all(engine)
    if seed:
        with SessionLocal() as db:
            if not db.query(Team).first():
                demo_team = Team(name="Engineering Alpha")
                demo_user = User(email="alex@teamdeploy.local", display_name="Alex Developer")
                db.add_all([demo_team, demo_user])
                db.flush()
                membership = Membership(team_id=demo_team.id, user_id=demo_user.id, role=Role.owner)
                demo_project = Project(
                    team_id=demo_team.id,
                    name="cloud-microservice",
                    repository_url="https://github.com/teamdeploy/cloud-microservice",
                    default_branch="main"
                )
                db.add_all([membership, demo_project])
                db.commit()

