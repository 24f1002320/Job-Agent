"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed application settings with safe local development defaults."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "CareerPilot AI"
    app_env: str = "development"
    debug: bool = True
    secret_key: str = "dev-only-insecure-key-change-in-env"
    host: str = "127.0.0.1"
    port: int = 8000

    database_url: str = "sqlite:///./careerpilot.db"
    storage_dir: str = "./storage"

    default_min_match_score: int = 70
    approval_token_ttl_hours: int = 48

    llm_provider: str = "mock"
    email_provider: str = "console"
    submitter_mode: str = "mock"

    llm_api_key: str = ""
    llm_model: str = ""
    gmail_credentials_file: str = ""
    gmail_token_file: str = ""

    seed_demo_data: bool = True

    @property
    def storage_path(self) -> Path:
        return Path(self.storage_dir)

    def ensure_storage_dirs(self) -> None:
        """Create local storage subdirectories if they do not exist."""
        for sub in ("master_resumes", "tailored", "evidence"):
            (self.storage_path / sub).mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
