from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field, HttpUrl, field_validator

from app.schemas.media import must_be_youtube


class OutputFormat(StrEnum):
    MP3 = "mp3"
    M4A = "m4a"
    FLAC = "flac"
    MP4 = "mp4"
    MOV = "mov"


class JobStatus(StrEnum):
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    COMPLETED = "completed"
    FAILED = "failed"


class DownloadRequest(BaseModel):
    url: HttpUrl
    format: OutputFormat = OutputFormat.MP3
    max_height: int | None = Field(default=None, ge=144, le=4320)

    @field_validator("url")
    @classmethod
    def must_be_youtube(cls, value: HttpUrl):
        return must_be_youtube(value)


class JobResponse(BaseModel):
    job_id: str
    status: JobStatus
    format: OutputFormat
    title: str | None = None
    error: str | None = None
    created_at: datetime
    completed_at: datetime | None = None


AUDIO_FORMATS = {
    OutputFormat.MP3,
    OutputFormat.M4A,
    OutputFormat.FLAC,
}

VIDEO_FORMATS = {
    OutputFormat.MP4,
    OutputFormat.MOV,
}
