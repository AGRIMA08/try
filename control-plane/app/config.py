from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "sqlite:///./teamdeploy.db"
    redis_url: str = "redis://localhost:6379/0"
    github_webhook_secret: str = "development-only-secret"
    app_secret_key: str = "dev-secret-key-teamdeploy-phase1"
    registry_host: str = "registry.local:5000"
    kubernetes_namespace: str = "teamdeploy"
    enable_mock_worker: bool = True
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def settings() -> Settings:
    return Settings()
