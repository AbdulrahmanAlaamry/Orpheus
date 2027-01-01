import logging

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


class OrpheusError(Exception):
    """Base domain exception for Orpheus."""


class MediaExtractionError(OrpheusError):
    """yt-dlp failed to inspect or extract the video."""


class MediaTimeoutError(OrpheusError):
    """yt-dlp took too long and was terminated."""


class JobNotFoundError(OrpheusError):
    """Could not find a job with the specified ID."""


class JobNotReadyError(OrpheusError):
    """Job with the specified ID is not ready."""


class JobCancelledError(OrpheusError):
    """Job was canceled before completion."""


class UpdateBusyError(OrpheusError):
    """The update cannot commence because the program is busy."""


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(MediaExtractionError)
    async def handle_extraction(request: Request, error: MediaExtractionError) -> JSONResponse:
        return _handle_exception(
            request,
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            error,
        )

    @app.exception_handler(MediaTimeoutError)
    async def handle_timeout(request: Request, error: MediaTimeoutError) -> JSONResponse:
        return _handle_exception(
            request,
            status.HTTP_504_GATEWAY_TIMEOUT,
            error,
        )

    @app.exception_handler(JobNotFoundError)
    async def handle_job_not_found(request: Request, error: JobNotFoundError) -> JSONResponse:
        return _handle_exception(
            request,
            status.HTTP_404_NOT_FOUND,
            error,
        )

    @app.exception_handler(JobNotReadyError)
    async def handle_job_not_ready(request: Request, error: JobNotReadyError) -> JSONResponse:
        return _handle_exception(
            request,
            status.HTTP_409_CONFLICT,
            error,
        )

    @app.exception_handler(UpdateBusyError)
    async def handle_update_busy(request: Request, error: UpdateBusyError) -> JSONResponse:
        return _handle_exception(
            request,
            status.HTTP_409_CONFLICT,
            error,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, _error: Exception) -> JSONResponse:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal server error."},
        )

    def _handle_exception(request: Request, status_code: int, error: OrpheusError) -> JSONResponse:
        logger.warning(
            "%s %s -> %s (%s): %s",
            request.method,
            request.url.path,
            status_code,
            type(error).__name__,
            error,
        )
        return JSONResponse(
            status_code=status_code,
            content={"detail": str(error)},
        )
