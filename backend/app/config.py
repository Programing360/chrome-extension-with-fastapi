from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env file."""

    api_key: str = "dev-secret-change-me"
    allowed_origin: str = "chrome-extension://your-extension-id-here"
    database_path: str = "data/clipper.db"

    supabase_url: str = ""
    supabase_key: str = ""
    supabase_table: str = "clipped_items"

    retry_poll_interval_seconds: int = 5
    retry_max_attempts: int = 5
    retry_base_delay_seconds: int = 2

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @property
    def resolved_database_path(self) -> Path:
        path = Path(self.database_path)
        if not path.is_absolute():
            path = BACKEND_DIR / path
        return path

    @property
    def valid_api_keys(self) -> list[str]:
        """Support comma-separated API keys for zero-downtime key rotation."""
        return [k.strip() for k in self.api_key.split(",") if k.strip()]

    @property
    def allowed_origins_list(self) -> list[str]:
        return [o.strip() for o in self.allowed_origin.split(",") if o.strip()]

    @property
    def supabase_configured(self) -> bool:
        return bool(
            self.supabase_url
            and self.supabase_key
            and "your-project-ref" not in self.supabase_url
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
