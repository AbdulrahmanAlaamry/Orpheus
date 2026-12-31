from typing import Annotated
from fastapi import APIRouter, Depends, Request

from app.schemas.system import UpdaterStatus
from app.services.updater import UpdaterService

router = APIRouter(prefix="/api/v1/system", tags=["system"])


def get_updater_service(request: Request) -> UpdaterService:
    return request.app.state.updater_service


@router.get("/updater", response_model=UpdaterStatus)
async def get_updater_status(
        updater: Annotated[UpdaterService, Depends(get_updater_service)],
) -> UpdaterStatus:
    return updater.get_status()

@router.post("/updater/run", response_model=UpdaterStatus)
async def trigger_update(
        updater: Annotated[UpdaterService, Depends(get_updater_service)]
) -> UpdaterStatus:
    return await updater.run_update()
