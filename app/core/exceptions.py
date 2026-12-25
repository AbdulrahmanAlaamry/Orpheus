from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse


class OrpheusError(Exception):
    """Base domain exception for Orpheus."""


class MediaExtractionError(OrpheusError):
    """yt-dlp failed to inspect or extract the video."""


class MediaTimeoutError(OrpheusError):
    """yt-dlp took too long and was terminated."""


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(MediaExtractionError)
    async def handle_extraction(_request: Request, error: MediaExtractionError):
        return _handle_exception(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            error,
        )

    @app.exception_handler(MediaTimeoutError)
    async def handle_timeout(_request: Request, error: MediaTimeoutError) -> JSONResponse:
        return _handle_exception(
            status.HTTP_504_GATEWAY_TIMEOUT,
            error,
        )

    def _handle_exception(status_code: int, error: OrpheusError) -> JSONResponse:
        return JSONResponse(
            status_code=status_code,
            content={"detail": str(error)},
        )
