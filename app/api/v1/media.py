from typing import Annotated

from fastapi import APIRouter, Depends

from app.schemas.media import InspectRequest, MediaInfo
from app.services.ytdlp import YtDlpService, get_yt_dlp_service

router = APIRouter(prefix="/api/v1/media", tags=["media"])


@router.post("/inspect", response_model=MediaInfo)
async def inspect_media(
        payload: InspectRequest,
        yt_dlp: Annotated[YtDlpService, Depends(get_yt_dlp_service)],
) -> MediaInfo:
    return await yt_dlp.inspect(str(payload.url))
