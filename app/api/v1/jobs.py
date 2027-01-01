from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import FileResponse, StreamingResponse

from app.schemas.jobs import DownloadRequest, JobResponse
from app.services.job_manager import JobManager

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


def get_job_manager(request: Request) -> JobManager:
    return request.app.state.job_manager


@router.post("", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
async def create_job(
        payload: DownloadRequest,
        manager: Annotated[JobManager, Depends(get_job_manager)],
) -> JobResponse:
    return manager.submit(payload)

@router.get("/{job_id}", response_model=JobResponse)
async def get_job(
        job_id: str,
        manager: Annotated[JobManager, Depends(get_job_manager)],
) -> JobResponse:
    return manager.get(job_id)

@router.post("/{job_id}/cancel", response_model=JobResponse)
async def cancel_job(
        job_id: str,
        manager: Annotated[JobManager, Depends(get_job_manager)],
) -> JobResponse:
    return manager.cancel(job_id)

@router.get("/{job_id}/file")
async def get_file(
        job_id: str,
        manager: Annotated[JobManager, Depends(get_job_manager)],
) -> FileResponse:
    file_path, filename = manager.get_file(job_id)
    return FileResponse(path=file_path, filename=filename)

@router.get("/{job_id}/events")
async def stream_job_events(
        job_id: str,
        manager: Annotated[JobManager, Depends(get_job_manager)],
) -> StreamingResponse:
    manager.get(job_id)

    async def event_stream():
        async for update in manager.subscribe(job_id):
            yield f"event: progress\ndata: {update.model_dump_json()}\n\n"

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        }
    )
