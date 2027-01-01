import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.staticfiles import StaticFiles

from app.api.v1.jobs import router as job_router
from app.api.v1.media import router as media_router
from app.api.v1.system import router as system_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging_config import configure_logging
from app.schemas.health import HealthResponse
from app.services.cleanup import CleanupService
from app.services.job_manager import JobManager
from app.services.updater import UpdaterService
from app.services.ytdlp import get_yt_dlp_service

logger = logging.getLogger(__name__)
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@asynccontextmanager
async def lifespan(orpheus: FastAPI) -> AsyncIterator[None]:
    config = get_settings()
    config.download_dir.mkdir(parents=True, exist_ok=True)
    yt_dlp = get_yt_dlp_service(config)
    orpheus.state.job_manager = JobManager(
        yt_dlp=yt_dlp,
        download_dir=config.download_dir,
        max_concurrent_jobs=config.max_concurrent_jobs,
    )

    cleanup = CleanupService(
        job_manager=orpheus.state.job_manager,
        download_dir=config.download_dir,
        ttl_seconds=config.file_ttl_seconds,
        interval_seconds=config.cleanup_interval_seconds,
    )
    cleanup.sweep_orphans()
    cleanup.start()

    updater = UpdaterService(
        job_manager=orpheus.state.job_manager,
        yt_dlp_path=config.yt_dlp_path,
        interval_seconds=config.auto_update_interval_seconds,
    )
    await updater.refresh_version()
    if config.auto_update_enabled:
        updater.start()

    orpheus.state.updater_service = updater
    logger.info(
        "%s v%s started (download_dir=%s, max_concurrent_jobs=%s, auto_update=%s)",
        config.app_name,
        config.app_version,
        config.download_dir,
        config.max_concurrent_jobs,
        config.auto_update_enabled,
    )

    yield

    logger.info("Shutting down %s...", config.app_name)
    await cleanup.stop()
    await updater.stop()
    await orpheus.state.job_manager.shutdown()
    logger.info("%s shutdown complete.", config.app_name)


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)

    orpheus = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
    )

    register_exception_handlers(orpheus)
    orpheus.include_router(media_router)
    orpheus.include_router(job_router)
    orpheus.include_router(system_router)

    @orpheus.get("/health", response_model=HealthResponse, tags=["system"])
    async def health_check(
            config: Annotated[Settings, Depends(get_settings)],
    ) -> HealthResponse:
        return HealthResponse(
            status="ok",
            app=config.app_name,
            version=config.app_version
        )

    if STATIC_DIR.is_dir():
        orpheus.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")

    return orpheus

app = create_app()
