from typing import Annotated
from fastapi import Depends, FastAPI

from app.core.config import Settings, get_settings
from app.schemas.health import HealthResponse
from app.api.v1.media import router as media_router
from app.core.exceptions import register_exception_handlers


def create_app() -> FastAPI:
    settings = get_settings()

    orpheus = FastAPI(
        title=settings.app_name,
        version=settings.app_version
    )

    register_exception_handlers(orpheus)
    orpheus.include_router(media_router)

    @orpheus.get("/health", response_model=HealthResponse, tags=["system"])
    async def health_check(
            config: Annotated[Settings, Depends(get_settings)],
    ) -> HealthResponse:
        return HealthResponse(
            status="ok",
            app=config.app_name,
            version=config.app_version
        )

    return orpheus

app = create_app()
