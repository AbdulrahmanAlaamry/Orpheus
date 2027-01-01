import asyncio
import logging
import subprocess
import sys

from app.core.config import Settings
from app.core.exceptions import UpdateBusyError
from app.schemas.system import UpdaterStatus
from app.services.job_manager import JobManager

logger = logging.getLogger(__name__)


class UpdaterService:
    def __init__(
            self,
            job_manager: JobManager,
            yt_dlp_path: str = "yt-dlp",
            interval_seconds: int = 86400,
    ) -> None:
        self._job_manager = job_manager
        self._yt_dlp_path = yt_dlp_path
        self._interval_seconds = interval_seconds
        self._lock = asyncio.Lock()
        self._task: asyncio.Task[None] | None = None
        self._status = UpdaterStatus()

    def get_status(self) -> UpdaterStatus:
        return self._status.model_copy()

    async def refresh_version(self) -> str | None:
        try:
            result = await asyncio.to_thread(
                subprocess.run,
                [self._yt_dlp_path, "--version"],
                capture_output=True,
                timeout=15,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if result.returncode == 0:
                self._status.current_version = result.stdout.strip()
                logger.info("Detected yt-dlp version: %s", self._status.current_version)
        except Exception as ex:
            logger.warning("Failed to detect yt-dlp version: %s", ex)
        return self._status.current_version

    async def run_update(self) -> UpdaterStatus:
        if self._lock.locked():
            raise UpdateBusyError("An update is already in progress.")

        if self._job_manager.active_count > 0:
            raise UpdateBusyError("Cannot update yt-dlp while downloads are in progress.")

        async with self._lock:
            self._status.updating = True
            self._status.last_checked_at = Settings.time_now()
            self._status.last_error = None
            old_version = self._status.current_version
            logger.info("Checking for yt-dlp updates (current=%s)...", old_version)

            try:
                cmd = [
                    sys.executable,
                    "-m",
                    "pip",
                    "install",
                    "--upgrade",
                    "yt-dlp[default]",
                ]

                result = await asyncio.to_thread(
                    subprocess.run,
                    cmd,
                    capture_output=True,
                    timeout=180,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                )

                if result.returncode != 0:
                    self._status.last_result = "failed"
                    self._status.last_error = result.stderr.strip() or "pip upgrade failed."
                    logger.error("yt-dlp update failed: %s", self._status.last_error)
                else:
                    new_version = await self.refresh_version()
                    if new_version and new_version != old_version:
                        self._status.last_result = "updated"
                        self._status.last_updated_at = Settings.time_now()
                        logger.info("yt-dlp updated: %s -> %s", old_version, new_version)
                    else:
                        self._status.last_result = "up_to_date"
                        logger.info("yt-dlp is already up to date (%s).", new_version)
            except Exception as ex:
                self._status.last_result = "failed"
                self._status.last_error = str(ex)
                logger.exception("Unexpected error during yt-dlp update")
            finally:
                self._status.updating = False

        return self.get_status()

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _loop(self) -> None:
        while True:
            await asyncio.sleep(self._interval_seconds)
            if self._job_manager.active_count > 0:
                logger.info("Skipping scheduled yt-dlp update: active downloads in progress.")
                continue
            try:
                await self.run_update()
            except UpdateBusyError:
                pass
