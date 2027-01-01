from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Orpheus"
    app_version: str = "0.1.0"
    log_level: str = "INFO"

    download_dir: Path = Path("./downloads")
    max_concurrent_jobs: int = 2
    yt_dlp_path: str = "yt-dlp"

    inspect_timeout_seconds: int = 30
    download_timeout_seconds: int = 600
    file_ttl_seconds: int = 1800
    cleanup_interval_seconds: int = 300
    auto_update_enabled: bool = True
    auto_update_interval_seconds: int = 86400

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    @staticmethod
    def time_now() -> datetime:
        return datetime.now(timezone.utc)


@lru_cache
def get_settings() -> Settings:
    return Settings()
