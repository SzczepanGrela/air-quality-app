from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_prefix="AQ_", extra="ignore")

    environment: str = "development"
    database_url: str = "postgresql+asyncpg://airquality:airquality@localhost:5432/airquality"
    database_sync_url: str = "postgresql+psycopg://airquality:airquality@localhost:5432/airquality"
    gios_base_url: str = "https://api.gios.gov.pl/pjp-api/v1/rest"
    collection_interval_seconds: int = 900
    station_sync_interval_seconds: int = 86400
    request_timeout_seconds: float = 20.0
    request_concurrency: int = 6
    stale_after_minutes: int = 180
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    model_dir: Path = Path("artifacts/models")
    tile_cache_dir: Path = Path("tile-cache")
    max_history_days: int = 3650
    rate_limit_per_minute: int = 120
    git_commit: str = "unknown"


@lru_cache
def get_settings() -> Settings:
    return Settings()
