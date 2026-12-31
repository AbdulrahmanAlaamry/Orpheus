from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse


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


class UpdateBusyError(OrpheusError):
    """The update cannot commence because the program is busy."""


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

    @app.exception_handler(JobNotFoundError)
    async def handle_job_not_found(_request: Request, error: JobNotFoundError) -> JSONResponse:
        return _handle_exception(
            status.HTTP_404_NOT_FOUND,
            error
        )

    @app.exception_handler(JobNotReadyError)
    async def handle_job_not_ready(_request: Request, error: JobNotReadyError) -> JSONResponse:
        return _handle_exception(
            status.HTTP_409_CONFLICT,
            error
        )

    @app.exception_handler(UpdateBusyError)
    async def handle_update_busy(_request: Request, error: UpdateBusyError) -> JSONResponse:
        return _handle_exception(
            status.HTTP_409_CONFLICT,
            error
        )

    def _handle_exception(status_code: int, error: OrpheusError) -> JSONResponse:
        return JSONResponse(
            status_code=status_code,
            content={"detail": str(error)},
        )
