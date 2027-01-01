import asyncio
import logging
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from app.core.config import Settings
from app.core.exceptions import JobNotFoundError, JobNotReadyError
from app.schemas.jobs import DownloadRequest, JobResponse, JobStatus, JobProgress, OutputFormat
from app.services.ytdlp import YtDlpService

logger = logging.getLogger(__name__)


@dataclass
class JobRecord:
    job_id: str
    url: str
    format: OutputFormat
    max_height: int | None
    status: JobStatus = JobStatus.QUEUED
    title: str | None = None
    file_path: Path | None = None
    error: str | None = None
    created_at: datetime = field(default_factory=lambda: Settings.time_now())
    completed_at: datetime | None = None
    progress: JobProgress | None = None
    subscribers: set[asyncio.Queue[JobResponse]] = field(default_factory=set)

    def to_response(self) -> JobResponse:
        return JobResponse(
            job_id=self.job_id,
            status=self.status,
            format=self.format,
            title=self.title,
            error=self.error,
            created_at=self.created_at,
            completed_at=self.completed_at,
            progress=self.progress
        )


class JobManager:
    TERMINAL_STATUSES = {JobStatus.COMPLETED, JobStatus.FAILED}


    def __init__(
            self,
            yt_dlp: YtDlpService,
            download_dir: Path,
            max_concurrent_jobs: int = 2,
    ) -> None:
        self._yt_dlp = yt_dlp
        self._download_dir = download_dir
        self._semaphore = asyncio.Semaphore(max_concurrent_jobs)
        self._jobs: dict[str, JobRecord] = {}
        self._tasks: set[asyncio.Task[None]] = set()

    @property
    def active_count(self) -> int:
        return sum(
            1 for job in self._jobs.values()
            if job.status not in self.TERMINAL_STATUSES
        )

    def submit(self, req: DownloadRequest) -> JobResponse:
        job_id = uuid4().hex
        record = JobRecord(
            job_id=job_id,
            url=str(req.url),
            format=req.format,
            max_height=req.max_height,
        )
        self._jobs[job_id] = record

        task = asyncio.create_task(self._run_job(record))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        logger.info("Job %s queued (format=%s, max_height=%s)", job_id, req.format, req.max_height)

        return record.to_response()

    async def _run_job(self, record: JobRecord) -> None:
        loop = asyncio.get_running_loop()

        def on_progress(new_status: JobStatus, progress: JobProgress | None) -> None:
            def _apply() -> None:
                record.status = new_status
                record.progress = progress
                self._notify(record)

            loop.call_soon_threadsafe(_apply)

        async with self._semaphore:
            record.status = JobStatus.DOWNLOADING
            self._notify(record)
            logger.info("Job %s started downloading", record.job_id)
            try:
                file_path, title = await self._yt_dlp.download(
                    url=record.url,
                    output_dir=self._download_dir,
                    job_id=record.job_id,
                    fmt=record.format,
                    max_height=record.max_height,
                    on_progress=on_progress,
                )
                record.file_path = file_path
                record.title = title
                record.progress = JobProgress(percent=100.0)
                record.status = JobStatus.COMPLETED
                logger.info("Job %s completed (%s): %s", record.job_id, record.format, title)
            except Exception as error:
                record.status = JobStatus.FAILED
                record.error = str(error)
                logger.error("Job %s failed: %s", record.job_id, error)
            finally:
                record.completed_at = Settings.time_now()
                self._notify(record)

    async def subscribe(self, job_id: str) -> AsyncIterator[JobResponse]:
        record = self._raise_if_not_found(job_id)

        initial = record.to_response()
        yield initial
        if initial.status in self.TERMINAL_STATUSES:
            return

        queue: asyncio.Queue[JobResponse] = asyncio.Queue()
        record.subscribers.add(queue)
        try:
            while True:
                update = await queue.get()
                yield update
                if update.status in self.TERMINAL_STATUSES:
                    return
        finally:
            record.subscribers.discard(queue)

    def get(self, job_id: str) -> JobResponse:
        return self._raise_if_not_found(job_id).to_response()

    def get_file(self, job_id: str) -> tuple[Path, str]:
        record = self._raise_if_not_found(job_id)
        if record.status != JobStatus.COMPLETED or not record.file_path or not record.file_path.exists():
            raise JobNotReadyError(f"Job '{job_id}' is not ready (status: {record.status}).")

        os_safe_title = "".join(c for c in (record.title or job_id) if c not in r'\/:*?"<>|').strip()
        filename = f"{os_safe_title or job_id}{record.file_path.suffix}"
        return record.file_path, filename

    async def shutdown(self) -> None:
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)

    def evict_expired(self, ttl_seconds: int) -> list[Path]:
        now = Settings.time_now()
        expired_dirs: list[Path] = []
        for job_id, record in list(self._jobs.items()):
            if (
                record.status in self.TERMINAL_STATUSES
                and record.completed_at is not None
                and (now - record.completed_at).total_seconds() >= ttl_seconds
            ):
                self._jobs.pop(job_id, None)
                expired_dirs.append(self._download_dir / job_id)
        return expired_dirs

    def _raise_if_not_found(self, job_id) -> JobRecord:
        record = self._jobs.get(job_id)
        if not record:
            raise JobNotFoundError(f"Job '{job_id}' not found.")
        return record

    @staticmethod
    def _notify(record: JobRecord) -> None:
        snapshot = record.to_response()
        for queue in list(record.subscribers):
            queue.put_nowait(snapshot)
