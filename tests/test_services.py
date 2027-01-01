import asyncio
import json
import subprocess
from datetime import timedelta
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.exceptions import UpdateBusyError
from app.schemas.jobs import JobProgress, JobStatus, OutputFormat
from app.services.cleanup import CleanupService
from app.services.job_manager import JobManager, JobRecord
from app.services.updater import UpdaterService
from app.services.ytdlp import YtDlpService


def test_cleanup_sweep_orphans_deletes_leftover_folders(tmp_path: Path) -> None:
    (tmp_path / "orphan1").mkdir()
    (tmp_path / "orphan1" / "stale.mp3").write_bytes(b"old")
    (tmp_path / "orphan2").mkdir()

    manager = JobManager(yt_dlp=YtDlpService(), download_dir=tmp_path)
    cleanup = CleanupService(job_manager=manager, download_dir=tmp_path)

    removed = cleanup.sweep_orphans()
    assert removed == 2
    assert list(tmp_path.iterdir()) == []


def test_cleanup_sweep_once_only_evicts_expired_jobs(tmp_path: Path) -> None:
    manager = JobManager(yt_dlp=YtDlpService(), download_dir=tmp_path)
    now = Settings.time_now()

    expired_dir = tmp_path / "old-job"
    fresh_dir = tmp_path / "new-job"
    expired_dir.mkdir()
    fresh_dir.mkdir()
    (expired_dir / "old-job.mp3").write_bytes(b"expired")
    (fresh_dir / "new-job.mp3").write_bytes(b"fresh")

    manager._jobs["old-job"] = JobRecord(
        job_id="old-job",
        url="https://youtu.be/abc",
        format=OutputFormat.MP3,
        max_height=None,
        status=JobStatus.COMPLETED,
        completed_at=now - timedelta(seconds=3600),
    )
    manager._jobs["new-job"] = JobRecord(
        job_id="new-job",
        url="https://youtu.be/xyz",
        format=OutputFormat.MP3,
        max_height=None,
        status=JobStatus.COMPLETED,
        completed_at=now - timedelta(seconds=30),
    )

    cleanup = CleanupService(job_manager=manager, download_dir=tmp_path, ttl_seconds=1800)
    removed = cleanup.sweep_once()

    assert removed == 1
    assert not expired_dir.exists()
    assert fresh_dir.exists()
    assert "old-job" not in manager._jobs
    assert "new-job" in manager._jobs


def test_updater_endpoint_returns_409_when_job_active(client: TestClient) -> None:
    manager: JobManager = client.app.state.job_manager
    manager._jobs["active-1"] = JobRecord(
        job_id="active-1",
        url="https://youtu.be/active",
        format=OutputFormat.MP3,
        max_height=None,
        status=JobStatus.DOWNLOADING,
    )

    response = client.post("/api/v1/system/updater/run")
    assert response.status_code == 409


def test_updater_transitions_updated_up_to_date_and_failed(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    manager = JobManager(yt_dlp=YtDlpService(), download_dir=tmp_path)
    updater = UpdaterService(job_manager=manager)
    updater._status.current_version = "2026.12.01"

    def fake_run_updated(cmd: list[str], **_kwargs) -> subprocess.CompletedProcess[str]:
        if "--version" in cmd:
            return subprocess.CompletedProcess(cmd, 0, stdout="2027.01.01\n", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="Successfully installed yt-dlp\n", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run_updated)
    status_after_upgrade = asyncio.run(updater.run_update())
    assert status_after_upgrade.last_result == "updated"
    assert status_after_upgrade.current_version == "2027.01.01"
    assert status_after_upgrade.last_updated_at is not None
    assert status_after_upgrade.updating is False

    # Second run with same version reports up_to_date
    status_same = asyncio.run(updater.run_update())
    assert status_same.last_result == "up_to_date"

    # Simulated pip failure records error cleanly
    def fake_run_failed(cmd: list[str], **_kwargs) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="No matching distribution")

    monkeypatch.setattr(subprocess, "run", fake_run_failed)
    status_failed = asyncio.run(updater.run_update())
    assert status_failed.last_result == "failed"
    assert status_failed.last_error == "No matching distribution"
    assert status_failed.updating is False


def test_updater_raises_when_active_download_present(tmp_path: Path) -> None:
    manager = JobManager(yt_dlp=YtDlpService(), download_dir=tmp_path)
    manager._jobs["busy"] = JobRecord(
        job_id="busy",
        url="https://youtu.be/busy",
        format=OutputFormat.MP3,
        max_height=None,
        status=JobStatus.QUEUED,
    )
    updater = UpdaterService(job_manager=manager)

    with pytest.raises(UpdateBusyError):
        asyncio.run(updater.run_update())


def test_ytdlp_streaming_parser_emits_progress_postprocess_and_title(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_id = "job123"
    fake_lines = [
        "ORPHEUS_PROGRESS:500|1000|NA|250.0|2.0\n",
        "ORPHEUS_POSTPROCESS:started\n",
        "ORPHEUS_TITLE:My Awesome Song\n",
    ]

    def fake_popen(cmd: list[str], **_kwargs) -> MagicMock:
        _ = cmd
        out_dir = tmp_path / job_id
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / f"{job_id}.mp3").write_bytes(b"MP3DATA")

        proc = MagicMock()
        proc.stdout = iter(fake_lines)
        proc.returncode = 0
        proc.wait.return_value = 0
        return proc

    monkeypatch.setattr(subprocess, "Popen", fake_popen)

    events: list[tuple[JobStatus, JobProgress | None]] = []
    service = YtDlpService()
    file_path, title = asyncio.run(
        service.download(
            url="https://youtu.be/abc",
            output_dir=tmp_path,
            job_id=job_id,
            fmt=OutputFormat.MP3,
            on_progress=lambda st, prog: events.append((st, prog)),
        )
    )

    assert file_path == tmp_path / job_id / f"{job_id}.mp3"
    assert title == "My Awesome Song"
    assert events == [
        (JobStatus.DOWNLOADING, JobProgress(percent=50.0, speed_bps=250.0, eta_seconds=2)),
        (JobStatus.CONVERTING, JobProgress(percent=100.0)),
    ]


def test_ytdlp_inspect_estimates_audio_and_video_sizes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_payload = {
        "id": "abc123",
        "title": "Sample Video",
        "uploader": "Channel",
        "duration": 100,
        "is_live": False,
        "formats": [
            {"vcodec": "none", "acodec": "mp4a.40.2", "ext": "m4a", "abr": 128, "filesize": 2_000_000},
            {"vcodec": "avc1", "acodec": "none", "ext": "mp4", "height": 1080, "tbr": 4000, "filesize": 50_000_000},
            # Bitrate fallback when filesize is absent: 2000 kbps * 100s / 8 = 25_000_000 bytes
            {"vcodec": "avc1", "acodec": "none", "ext": "mp4", "height": 720, "tbr": 2000},
        ],
    }

    def fake_run(cmd: list[str], **_kwargs) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(fake_payload), stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)
    info = asyncio.run(YtDlpService().inspect("https://youtu.be/abc123"))

    assert info.available_heights == [1080, 720]
    assert info.estimated_audio_bytes == 2_000_000
    assert info.estimated_video_bytes == {
        1080: 52_000_000,
        720: 27_000_000,
    }
