import enum
import uuid
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field


class RoleEnum(str, enum.Enum):
    owner = "owner"
    admin = "admin"
    developer = "developer"
    collaborator = "collaborator"
    viewer = "viewer"


class TeamCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)


class TeamResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    slug: str | None = None
    plan: str | None = "free"
    created_at: datetime


class SignUpRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=3, max_length=320)
    password: str = Field(..., min_length=6, max_length=128)
    workspace_name: Optional[str] = Field(None, max_length=120)


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=320)
    password: str = Field(..., min_length=1, max_length=128)


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    email: str
    display_name: str
    created_at: datetime


class TeamMemberResponse(BaseModel):
    id: uuid.UUID
    team_id: uuid.UUID
    user_id: uuid.UUID
    email: str
    display_name: str
    role: str
    created_at: datetime


class InviteMemberRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=320)
    display_name: str = Field(..., min_length=1, max_length=120)
    role: RoleEnum = RoleEnum.collaborator


class AuthResponse(BaseModel):
    token: str
    user: UserResponse
    workspaces: list[TeamResponse]



class ProjectCreate(BaseModel):
    team_id: uuid.UUID
    name: str = Field(..., min_length=1, max_length=120)
    repository_url: str | None = Field(None, max_length=2048)
    default_branch: str = Field("main", max_length=255)


class ProjectResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    team_id: uuid.UUID
    name: str
    repository_url: str | None
    default_branch: str
    created_at: datetime


class BuildCreate(BaseModel):
    commit_sha: str = Field("HEAD", min_length=1, max_length=64)


class BuildResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    project_id: uuid.UUID
    commit_sha: str
    status: str
    image_uri: str | None
    created_at: datetime


class DeploymentCreate(BaseModel):
    build_id: uuid.UUID
    environment: str = Field("staging", max_length=32)


class DeploymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    project_id: uuid.UUID
    build_id: uuid.UUID
    environment: str
    status: str
    live_url: str | None
    created_at: datetime


class WebhookDeliveryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    delivery_id: str
    event_type: str
    payload: dict
    created_at: datetime


class ManifestPreviewRequest(BaseModel):
    environment: str = Field("staging", description="Target environment (staging or production)")
    replicas: int = Field(2, ge=1, le=20)
    container_port: int = Field(8000, ge=1, le=65535)
    host_domain: str | None = None
    env_vars: dict[str, str] = Field(default_factory=dict)


class ManifestPreviewResponse(BaseModel):
    deployment_yaml: str
    service_yaml: str
    ingress_yaml: str
    combined_yaml: str


class SmallAppCreate(BaseModel):
    team_id: uuid.UUID
    name: str = Field(..., min_length=1, max_length=120)
    slug: str | None = Field(None, max_length=120)
    description: str | None = Field("", max_length=500)
    runtime: str = Field("python", description="Runtime: python or static")
    code: str = Field(..., description="App source code or HTML")
    env_vars: dict[str, str] = Field(default_factory=dict)
    is_public: bool = True


class SmallAppUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    code: str | None = None
    env_vars: dict[str, str] | None = None
    is_public: bool | None = None


class SmallAppResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    team_id: uuid.UUID
    name: str
    slug: str
    description: str | None
    runtime: str
    entrypoint: str
    code: str
    port: int | None
    status: str
    is_public: bool
    live_url: str | None = None
    created_at: datetime


class AppLogsResponse(BaseModel):
    app_id: uuid.UUID
    logs: list[str]


class GenerateAppRequest(BaseModel):
    prompt: str = Field(..., min_length=3, max_length=2000)
    app_name: str | None = Field(None, max_length=120)


class GeneratedAppResponse(BaseModel):
    name: str
    slug: str
    runtime: str
    description: str
    code: str
    generator_mode: str


class TemplateInfo(BaseModel):
    key: str
    name: str
    slug: str
    runtime: str
    description: str
    code: str

