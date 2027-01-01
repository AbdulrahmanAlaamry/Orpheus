from pydantic import BaseModel, HttpUrl, field_validator

ALLOWED_YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
}


class InspectRequest(BaseModel):
    url: HttpUrl

    @field_validator("url")
    @classmethod
    def must_be_youtube(cls, value: HttpUrl) -> HttpUrl:
        return must_be_youtube(value)


class MediaInfo(BaseModel):
    video_id: str
    title: str
    uploader: str | None = None
    duration_seconds: int | None = None
    thumbnail: str | None = None
    is_live: bool = False
    available_heights: list[int] = []
    estimated_audio_bytes: int | None = None
    estimated_video_bytes: dict[int, int] = {}


def must_be_youtube(value: HttpUrl) -> HttpUrl:
    host = (value.host or "").lower()
    if host not in ALLOWED_YOUTUBE_HOSTS:
        raise ValueError("Only YouTube URLs are supported right now.")
    return value
