import asyncio
import json
import subprocess
from pathlib import Path
from typing import Annotated, Sequence

from fastapi import Depends

from app.core.config import Settings, get_settings
from app.core.exceptions import MediaExtractionError, MediaTimeoutError
from app.schemas.jobs import OutputFormat, AUDIO_FORMATS, VIDEO_FORMATS
from app.schemas.media import MediaInfo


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
    ) -> tuple[Path, str]:
        job_dir = output_dir / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        output_template = str(job_dir / f"{job_id}.%(ext)s")

        cmd = [
            self.binary_path,
            "--no-playlist",
            "--no-warnings",
            "--no-simulate",
            "--print", "after_move:%(title)s",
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
        result = await self._run_process(cmd, self.download_timeout_seconds)

        if result.returncode != 0:
            raise MediaExtractionError(result.stderr.strip() or "Download failed.")

        files = [p for p in job_dir.iterdir() if p.is_file()]
        if not files:
            raise MediaExtractionError("Download finished, but no output file was produced.")

        output_result = result.stdout.strip()
        title = output_result.splitlines()[-1] if output_result else job_id
        return files[0], title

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
