import asyncio
import json
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Sequence

from fastapi import Depends

from app.core.config import Settings, get_settings
from app.core.exceptions import JobCancelledError, MediaExtractionError, MediaTimeoutError
from app.schemas.jobs import JobStatus, JobProgress, OutputFormat, AUDIO_FORMATS, VIDEO_FORMATS
from app.schemas.media import MediaInfo

ProgressCallback = Callable[[JobStatus, JobProgress | None], None]
ProcessStartCallback = Callable[[subprocess.Popen[str]], None]


def _parse_float(raw: str) -> float | None:
    try:
        return float(raw)
    except ValueError:
        return None


def _estimate_format_bytes(fmt: dict, duration_seconds: float | None) -> int | None:
    for key in ("filesize", "filesize_approx"):
        raw = fmt.get(key)
        if isinstance(raw, (int, float)) and raw > 0:
            return int(raw)

    if duration_seconds and duration_seconds > 0:
        for key in ("tbr", "vbr", "abr"):
            bitrate_kbps = fmt.get(key)
            if isinstance(bitrate_kbps, (int, float)) and bitrate_kbps > 0:
                return int((bitrate_kbps * 1000 / 8) * duration_seconds)
    return None


def _estimate_media_sizes(
    formats: list[dict],
    heights: list[int],
    duration_seconds: float | None,
) -> tuple[int | None, dict[int, int]]:
    # yt-dlp returns `formats` ordered from worst to best by its own ranking.
    # Prefer direct HTTPS streams with an exact `filesize` so we avoid inflated
    # peak-bitrate `filesize_approx` values from HLS/m3u8 manifests.
    def _pick_best(candidates: list[dict], preferred_ext: str) -> dict | None:
        if not candidates:
            return None
        for predicate in (
            lambda f: f.get("ext") == preferred_ext and f.get("protocol") == "https" and bool(f.get("filesize")),
            lambda f: f.get("ext") == preferred_ext and f.get("protocol") == "https",
            lambda f: f.get("protocol") == "https" and bool(f.get("filesize")),
            lambda f: f.get("ext") == preferred_ext,
            lambda _f: True,
        ):
            matches = [f for f in candidates if predicate(f)]
            if matches:
                return matches[-1]
        return candidates[-1]

    audio_streams = [
        f for f in formats
        if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none")
    ]
    best_audio = _pick_best(audio_streams, "m4a")
    best_audio_bytes = (
        _estimate_format_bytes(best_audio, duration_seconds)
        if best_audio
        else None
    )

    video_sizes: dict[int, int] = {}
    for height in heights:
        candidates = [
            f for f in formats
            if f.get("vcodec") != "none" and f.get("height") == height
        ]
        chosen = _pick_best(candidates, "mp4")
        if not chosen:
            continue
        v_bytes = _estimate_format_bytes(chosen, duration_seconds)
        if v_bytes is not None:
            needs_audio = chosen.get("acodec") in (None, "none")
            video_sizes[height] = v_bytes + (best_audio_bytes or 0 if needs_audio else 0)

    return best_audio_bytes, video_sizes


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

        formats = data.get("formats", [])
        duration = data.get("duration")

        heights: list[int] = sorted(
            {
                fmt["height"]
                for fmt in formats
                if fmt.get("vcodec") != "none" and isinstance(fmt.get("height"), int)
            },
            reverse=True,
        )

        estimated_audio_bytes, estimated_video_bytes = _estimate_media_sizes(
            formats, heights, duration
        )

        return MediaInfo(
            video_id=data["id"],
            title=data.get("title", "Untitled"),
            uploader=data.get("uploader"),
            duration_seconds=duration,
            thumbnail=data.get("thumbnail"),
            is_live=bool(data.get("is_live", False)),
            available_heights=heights,
            estimated_audio_bytes=estimated_audio_bytes,
            estimated_video_bytes=estimated_video_bytes,
        )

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
            cancel_event,
            on_process_start,
        )

    def _run_download_streaming(
            self,
            cmd: Sequence[str],
            job_dir: Path,
            job_id: str,
            on_progress: ProgressCallback | None,
            cancel_event: threading.Event | None = None,
            on_process_start: ProcessStartCallback | None = None,
    ) -> tuple[Path, str]:
        if cancel_event and cancel_event.is_set():
            raise JobCancelledError("Download cancelled.")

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

        if on_process_start:
            on_process_start(process)

        if cancel_event and cancel_event.is_set():
            process.kill()
            process.wait()
            raise JobCancelledError("Download cancelled.")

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
                if cancel_event and cancel_event.is_set():
                    process.kill()
                    break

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

        if cancel_event and cancel_event.is_set():
            raise JobCancelledError("Download cancelled.")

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
