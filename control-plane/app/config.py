from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    data_dir: str = ""
    storage_dir: str = ""
    database_url: str = ""
    redis_url: str = "redis://localhost:6379/0"
    github_webhook_secret: str = "development-only-secret"
    app_secret_key: str = "dev-secret-key-teamdeploy-phase1"
    registry_host: str = "registry.local:5000"
    kubernetes_namespace: str = "teamdeploy"
    enable_mock_worker: bool = True
    allow_raw_code: bool = False
    signup_open: bool = False
    admin_emails: str = ""
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    def admin_email_set(self) -> set[str]:
        return {e.strip().lower() for e in self.admin_emails.split(",") if e.strip()}

    def resolved_database_url(self) -> str:
        """Return configured DATABASE_URL or place SQLite inside DATA_DIR when mounted."""
        if self.database_url:
            return self.database_url
        if self.data_dir:
            db_path = Path(self.data_dir) / "teamdeploy.db"
            db_path.parent.mkdir(parents=True, exist_ok=True)
            return f"sqlite:///{db_path.as_posix()}"
        return "sqlite:///./teamdeploy.db"

    def resolved_storage_dir(self) -> Path:
        """Return persistent directory for sandboxed micro-apps and their SQLite DBs."""
        if self.storage_dir:
            p = Path(self.storage_dir)
        elif self.data_dir:
            p = Path(self.data_dir) / "apps_storage"
        else:
            p = Path(__file__).parent.parent / "apps_storage"
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache
def settings() -> Settings:
    return Settings()
