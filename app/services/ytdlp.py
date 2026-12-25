import asyncio
import json
from typing import Annotated

from fastapi import Depends

from app.core.config import Settings, get_settings
from app.core.exceptions import MediaExtractionError, MediaTimeoutError
from app.schemas.media import MediaInfo


class YtDlpService:
    def __init__(self, binary_path: str = "yt-dlp", timeout_seconds: int = 30) -> None:
        self.binary_path = binary_path
        self.timeout_seconds = timeout_seconds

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

        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as error:
            raise MediaExtractionError(
                f"yt-dlp executable not found at '{self.binary_path}'."
            ) from error

        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(),
                timeout=self.timeout_seconds
            )
        except TimeoutError as error:
            process.kill()
            await process.wait()
            raise MediaTimeoutError("Timed out while inspecting the video.") from error

        if process.returncode != 0:
            error_msg = stderr.decode(errors="replace").strip()
            raise MediaExtractionError(error_msg or "Failed to inspect video.")

        data = json.loads(stdout.decode(errors="replace"))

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


def get_yt_dlp_service(
        config: Annotated[Settings, Depends(get_settings)]
) -> YtDlpService:
    return YtDlpService(
        binary_path=config.yt_dlp_path,
        timeout_seconds=config.inspect_timeout_seconds,
    )
