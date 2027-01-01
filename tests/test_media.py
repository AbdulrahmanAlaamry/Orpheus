import pytest
from fastapi.testclient import TestClient

from app.core.exceptions import MediaExtractionError, MediaTimeoutError
from tests.conftest import FakeYtDlpService


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://youtu.be/dQw4w9WgXcQ",
        "https://music.youtube.com/watch?v=dQw4w9WgXcQ",
    ],
)
def test_inspect_valid_youtube_urls(
    client: TestClient,
    fake_ytdlp: FakeYtDlpService,
    url: str,
) -> None:
    response = client.post("/api/v1/media/inspect", json={"url": url})
    assert response.status_code == 200
    body = response.json()
    assert body["video_id"] == fake_ytdlp.inspect_result.video_id
    assert body["title"] == fake_ytdlp.inspect_result.title
    assert body["available_heights"] == fake_ytdlp.inspect_result.available_heights
    assert body["estimated_audio_bytes"] == fake_ytdlp.inspect_result.estimated_audio_bytes
    assert body["estimated_video_bytes"] == {
        str(k): v for k, v in fake_ytdlp.inspect_result.estimated_video_bytes.items()
    }


@pytest.mark.parametrize(
    "bad_url",
    [
        "https://example.com/watch?v=123",
        "http://127.0.0.1:8000/health",
        "http://localhost/admin",
        "file:///etc/passwd",
        "not-even-a-url",
    ],
)
def test_inspect_rejects_non_youtube_and_ssrf_urls(client: TestClient, bad_url: str) -> None:
    response = client.post("/api/v1/media/inspect", json={"url": bad_url})
    assert response.status_code == 422


def test_inspect_extraction_error_maps_to_422(
    client: TestClient,
    fake_ytdlp: FakeYtDlpService,
) -> None:
    fake_ytdlp.inspect_error = MediaExtractionError("Video unavailable")
    response = client.post(
        "/api/v1/media/inspect",
        json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
    )
    assert response.status_code == 422
    assert response.json() == {"detail": "Video unavailable"}


def test_inspect_timeout_maps_to_504(
    client: TestClient,
    fake_ytdlp: FakeYtDlpService,
) -> None:
    fake_ytdlp.inspect_error = MediaTimeoutError("Timed out while inspecting the video.")
    response = client.post(
        "/api/v1/media/inspect",
        json={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
    )
    assert response.status_code == 504
    assert response.json() == {"detail": "Timed out while inspecting the video."}
