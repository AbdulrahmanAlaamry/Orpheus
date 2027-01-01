import asyncio
import json
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Sequence

from fastapi import Depends

from app.core.config import Settings, get_settings
from app.core.exceptions import MediaExtractionError, MediaTimeoutError
from app.schemas.jobs import JobStatus, JobProgress, OutputFormat, AUDIO_FORMATS, VIDEO_FORMATS
from app.schemas.media import MediaInfo

ProgressCallback = Callable[[JobStatus, JobProgress | None], None]


def _parse_float(raw: str) -> float | None:
    try:
        return float(raw)
    except ValueError:
        return None


class YtDlpService:
    def __init__(
            self,
            binary_path: str = "yt-dlp",
            inspect_timeout_seconds: int = 30,
            download_timeout_seconds: int = 600
    ) -> None:
        self.binary_path = binary_path
        self.inspect_timeout_seconds = inspect_timeout_seconds
        self.download_timeout_seconds = download_timeout_seconds

    async def inspect(self, url: str) -> MediaInfo:
        cmd = [
            self.binary_path,
            "--force-ipv4",
            "--dump-single-json",
            "--no-download",
            "--no-playlist",
            "--no-warnings",
            "--",
            url,
        ]

        result = await self._run_process(cmd, self.inspect_timeout_seconds)
        if result.returncode != 0:
            error_msg = result.stderr.strip()
            raise MediaExtractionError(error_msg or "Failed to inspect video.")

        data = json.loads(result.stdout)

        heights: list[int] = sorted(
            {
                fmt["height"]
                for fmt in data.get("formats", [])
                if fmt.get("vcodec") != "none" and isinstance(fmt.get("height"), int)
            },
            reverse=True,
        )

        return MediaInfo(
            video_id=data["id"],
            title=data.get("title", "Untitled"),
            uploader=data.get("uploader"),
            duration_seconds=data.get("duration"),
            thumbnail=data.get("thumbnail"),
            is_live=bool(data.get("is_live", False)),
            available_heights=heights
        )

    async def download(
            self,
            url: str,
            output_dir: Path,
            job_id: str,
            fmt: OutputFormat,
            max_height: int | None = None,
            on_progress: ProgressCallback | None = None,
    ) -> tuple[Path, str]:
        job_dir = output_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        output_template = str(job_dir / f"{job_id}.%(ext)s")

        cmd = [
            self.binary_path,
            "--force-ipv4",
            "--no-playlist",
            "--no-simulate",
            "--concurrent-fragments", "4",
            "--http-chunk-size", "10M",
            "--progress",
            "--newline",
            "--progress-template",
            ("download:ORPHEUS_PROGRESS:%(progress.downloaded_bytes)s|%(progress.total_bytes)s"
             "|%(progress.total_bytes_estimate)s|%(progress.speed)s|%(progress.eta)s"),
            "--progress-template",
            "postprocess:ORPHEUS_POSTPROCESS:%(progress.status)s",
            "--print",
            "after_move:ORPHEUS_TITLE:%(title)s",
            "-o", output_template
        ]

        if fmt in AUDIO_FORMATS:
            cmd += ["-x", "--audio-format", fmt.value, "--audio-quality", "0", "--add-metadata"]
        elif fmt in VIDEO_FORMATS:
            selector = (
                f"bv*[height<={max_height}][ext=mp4]+ba[ext=m4a]/b[height<={max_height}]/bv*+ba/b"
                if max_height
                else "bv*[ext=mp4]+ba[ext=m4a]/bv*+ba/b"
            )
            cmd += ["-f", selector, "--remux-video", fmt.value]

        cmd += ["--", url]
        return await asyncio.to_thread(
            self._run_download_streaming,
            cmd,
            job_dir,
            job_id,
            on_progress,
        )

    def _run_download_streaming(
            self,
            cmd: Sequence[str],
            job_dir: Path,
            job_id: str,
            on_progress: ProgressCallback | None,
    ) -> tuple[Path, str]:
        try:
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
        except FileNotFoundError as error:
            raise MediaExtractionError(
                f"yt-dlp executable not found at '{self.binary_path}'."
            ) from error

        timed_out = False

        def _kill_on_timeout() -> None:
            nonlocal timed_out
            timed_out = True
            process.kill()

        timer = threading.Timer(self.download_timeout_seconds, _kill_on_timeout)
        timer.start()

        title: str | None = None
        tail_logs: list[str] = []

        try:
            assert process.stdout is not None
            for raw_line in process.stdout:
                line = raw_line.strip()
                if not line:
                    continue

                if line.startswith("ORPHEUS_PROGRESS:"):
                    parts = line.removeprefix("ORPHEUS_PROGRESS:").split("|")
                    if len(parts) == 5 and on_progress:
                        downloaded = _parse_float(parts[0])
                        total = _parse_float(parts[1]) or _parse_float(parts[2])
                        speed = _parse_float(parts[3])
                        eta = _parse_float(parts[4])
                        percent = (
                            min(round((downloaded / total) * 100, 1), 100.0)
                            if downloaded is not None and total and total > 0
                            else None
                        )
                        on_progress(
                            JobStatus.DOWNLOADING,
                            JobProgress(
                                percent=percent,
                                speed_bps=speed,
                                eta_seconds=int(eta) if eta is not None else None
                            ),
                        )
                elif line.startswith("ORPHEUS_POSTPROCESS:"):
                    if on_progress:
                        on_progress(JobStatus.CONVERTING, JobProgress(percent=100.0))
                elif line.startswith("ORPHEUS_TITLE:"):
                    title = line.removeprefix("ORPHEUS_TITLE:").strip()
                else:
                    tail_logs.append(line)
                    if len(tail_logs) > 20:
                        tail_logs.pop(0)

            process.wait()
        finally:
            timer.cancel()

        if timed_out:
            raise MediaTimeoutError("Timed out while downloading the video.")

        if process.returncode != 0:
            raise MediaExtractionError("\n".join(tail_logs) or "Download failed.")

        files = [p for p in job_dir.iterdir() if p.is_file()]
        if not files:
            raise MediaExtractionError("Download finished, but no output file was produced.")

        return files[0], title or job_id

    async def _run_process(self, cmd: Sequence[str], timeout_seconds: int):
        try:
            return await asyncio.to_thread(
                subprocess.run,
                cmd,
                capture_output=True,
                timeout=timeout_seconds,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
        except FileNotFoundError as error:
            raise MediaExtractionError(
                f"yt-dlp executable not found at '{self.binary_path}'."
            ) from error
        except subprocess.TimeoutExpired as error:
            raise MediaTimeoutError("yt-dlp timed out.") from error


def get_yt_dlp_service(
        config: Annotated[Settings, Depends(get_settings)]
) -> YtDlpService:
    return YtDlpService(
        binary_path=config.yt_dlp_path,
        inspect_timeout_seconds=config.inspect_timeout_seconds,
        download_timeout_seconds=config.download_timeout_seconds
    )
