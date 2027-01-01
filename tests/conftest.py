import asyncio
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.exceptions import JobCancelledError
from app.main import create_app
from app.schemas.jobs import JobProgress, JobStatus, OutputFormat
from app.schemas.media import MediaInfo
from app.services.updater import UpdaterService
from app.services.ytdlp import ProcessStartCallback, ProgressCallback, get_yt_dlp_service


class FakeYtDlpService:

    def __init__(self) -> None:
        self.inspect_result = MediaInfo(
            video_id="4Zbnvh6I4k4",
            title="Monkey Man",
            uploader="The Rolling Stones",
            duration_seconds=251,
            thumbnail="https://i.ytimg.com/vi_webp/4Zbnvh6I4k4/maxresdefault.webp",
            is_live=False,
            available_heights=[720, 480, 360, 240, 144],
            estimated_audio_bytes=4_200_000,
            estimated_video_bytes={720: 45_000_000, 480: 25_000_000},
        )
        self.inspect_error: Exception | None = None
        self.download_error: Exception | None = None
        self.download_delay: float = 0.0
        self.download_title: str = "Test Video: Best/Mix?"
        self.download_content: bytes = b"FAKE-MEDIA-BYTES"

    async def inspect(self, url: str) -> MediaInfo:
        _ = url
        if self.inspect_error is not None:
            raise self.inspect_error
        return self.inspect_result

    async def download(
        self,
        url: str,
        output_dir: Path,
        job_id: str,
        fmt: OutputFormat,
        max_height: int | None = None,
        on_progress: ProgressCallback | None = None,
        cancel_event: threading.Event | None = None,
        on_process_start: ProcessStartCallback | None = None,
    ) -> tuple[Path, str]:
        _ = (url, max_height, on_process_start)
        if self.download_delay > 0:
            elapsed = 0.0
            step = 0.01
            while elapsed < self.download_delay:
                if cancel_event and cancel_event.is_set():
                    raise JobCancelledError("Download cancelled.")
                await asyncio.sleep(step)
                elapsed += step
        if cancel_event and cancel_event.is_set():
            raise JobCancelledError("Download cancelled.")
        if self.download_error is not None:
            raise self.download_error

        if on_progress is not None:
            on_progress(
                JobStatus.DOWNLOADING,
                JobProgress(percent=50.0, speed_bps=1_000_000.0, eta_seconds=2),
            )
            await asyncio.sleep(0)
            on_progress(JobStatus.CONVERTING, JobProgress(percent=100.0))
            await asyncio.sleep(0)

        job_dir = output_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        file_path = job_dir / f"{job_id}.{fmt.value}"
        file_path.write_bytes(self.download_content)
        return file_path, self.download_title


@pytest.fixture
def fake_ytdlp() -> FakeYtDlpService:
    return FakeYtDlpService()


@pytest.fixture
def client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fake_ytdlp: FakeYtDlpService,
) -> Iterator[TestClient]:
    monkeypatch.setenv("DOWNLOAD_DIR", str(tmp_path))
    monkeypatch.setenv("AUTO_UPDATE_ENABLED", "false")
    get_settings.cache_clear()

    async def _fake_refresh_version(self: UpdaterService) -> str:
        self._status.current_version = "2026.12.12"
        return "2026.12.12"

    monkeypatch.setattr(UpdaterService, "refresh_version", _fake_refresh_version)

    test_app = create_app()
    test_app.dependency_overrides[get_yt_dlp_service] = lambda: fake_ytdlp

    with TestClient(test_app) as test_client:
        test_app.state.job_manager._yt_dlp = fake_ytdlp
        yield test_client

    test_app.dependency_overrides.clear()
    get_settings.cache_clear()
