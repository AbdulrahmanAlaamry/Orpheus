import asyncio
import logging
import shutil
from pathlib import Path

from app.services.job_manager import JobManager

logger = logging.getLogger(__name__)


class CleanupService:
    def __init__(
            self,
            job_manager: JobManager,
            download_dir: Path,
            ttl_seconds: int = 1800,
            interval_seconds: int = 300,
    ) -> None:
        self._job_manager = job_manager
        self._download_dir = download_dir
        self._ttl_seconds = ttl_seconds
        self._interval_seconds = interval_seconds
        self._task: asyncio.Task[None] | None = None

    def sweep_orphans(self) -> int:
        if not self._download_dir.exists():
            return 0
        removed = 0
        for entry in self._download_dir.iterdir():
            if entry.is_dir():
                shutil.rmtree(entry, ignore_errors=True)
                removed += 1
        if removed:
            logger.info("Removed %d orphaned download folder(s) on startup.", removed)
        return removed

    def sweep_once(self) -> int:
        expired_dirs = self._job_manager.evict_expired(self._ttl_seconds)
        for folder in expired_dirs:
            shutil.rmtree(folder, ignore_errors=True)
        if expired_dirs:
            logger.info("Cleaned up %d expired download job(s).", len(expired_dirs))
        return len(expired_dirs)

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(self._interval_seconds)
            self.sweep_once()
