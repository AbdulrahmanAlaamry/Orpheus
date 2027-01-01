import json
import time
from urllib.parse import unquote

from fastapi.testclient import TestClient

from app.core.exceptions import MediaExtractionError
from tests.conftest import FakeYtDlpService

VALID_URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"


def _wait_for_terminal(client: TestClient, job_id: str, timeout: float = 2.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        resp = client.get(f"/api/v1/jobs/{job_id}")
        assert resp.status_code == 200
        data = resp.json()
        if data["status"] in {"completed", "failed", "cancelled"}:
            return data
        time.sleep(0.01)
    raise AssertionError(f"Job {job_id} did not finish within {timeout}s")


def test_job_create_complete_and_download_file(
    client: TestClient,
    fake_ytdlp: FakeYtDlpService,
) -> None:
    create_resp = client.post("/api/v1/jobs", json={"url": VALID_URL, "format": "mp3"})
    assert create_resp.status_code == 202
    job_id = create_resp.json()["job_id"]

    final_job = _wait_for_terminal(client, job_id)
    assert final_job["status"] == "completed"
    assert final_job["title"] == fake_ytdlp.download_title
    assert final_job["progress"]["percent"] == 100.0
    assert final_job["file_size_bytes"] == len(fake_ytdlp.download_content)
    assert final_job["completed_at"] is not None

    file_resp = client.get(f"/api/v1/jobs/{job_id}/file")
    assert file_resp.status_code == 200
    assert file_resp.content == fake_ytdlp.download_content
    # Illegal filename characters (:, /, ?) must be stripped in Content-Disposition
    disposition = unquote(file_resp.headers["content-disposition"])
    assert "Test Video BestMix.mp3" in disposition


def test_job_validation_errors(client: TestClient) -> None:
    assert client.post("/api/v1/jobs", json={"url": "https://evil.com/v"}).status_code == 422
    assert (
        client.post("/api/v1/jobs", json={"url": VALID_URL, "format": "mp4", "max_height": 50}).status_code
        == 422
    )
    assert client.post("/api/v1/jobs", json={"url": VALID_URL, "format": "avi"}).status_code == 422


def test_missing_job_returns_404(client: TestClient) -> None:
    assert client.get("/api/v1/jobs/doesnotexist").status_code == 404
    assert client.get("/api/v1/jobs/doesnotexist/file").status_code == 404
    assert client.get("/api/v1/jobs/doesnotexist/events").status_code == 404
    assert client.post("/api/v1/jobs/doesnotexist/cancel").status_code == 404


def test_cancel_active_job(
    client: TestClient,
    fake_ytdlp: FakeYtDlpService,
) -> None:
    fake_ytdlp.download_delay = 1.0
    create_resp = client.post("/api/v1/jobs", json={"url": VALID_URL, "format": "mp4"})
    assert create_resp.status_code == 202
    job_id = create_resp.json()["job_id"]

    cancel_resp = client.post(f"/api/v1/jobs/{job_id}/cancel")
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "cancelled"

    final_job = _wait_for_terminal(client, job_id)
    assert final_job["status"] == "cancelled"
    assert client.get(f"/api/v1/jobs/{job_id}/file").status_code == 409


def test_failed_job_and_file_not_ready_returns_409(
    client: TestClient,
    fake_ytdlp: FakeYtDlpService,
) -> None:
    fake_ytdlp.download_error = MediaExtractionError("HTTP Error 403: Forbidden")
    create_resp = client.post("/api/v1/jobs", json={"url": VALID_URL, "format": "mp3"})
    assert create_resp.status_code == 202
    job_id = create_resp.json()["job_id"]

    final_job = _wait_for_terminal(client, job_id)
    assert final_job["status"] == "failed"
    assert final_job["error"] == "HTTP Error 403: Forbidden"

    file_resp = client.get(f"/api/v1/jobs/{job_id}/file")
    assert file_resp.status_code == 409


def test_sse_events_stream(
    client: TestClient,
    fake_ytdlp: FakeYtDlpService,
) -> None:
    fake_ytdlp.download_delay = 0.05
    create_resp = client.post("/api/v1/jobs", json={"url": VALID_URL, "format": "mp3"})
    assert create_resp.status_code == 202
    job_id = create_resp.json()["job_id"]

    frames: list[dict] = []
    with client.stream("GET", f"/api/v1/jobs/{job_id}/events") as response:
        assert response.status_code == 200
        assert "text/event-stream" in response.headers["content-type"]
        for line in response.iter_lines():
            if line.startswith("data: "):
                frames.append(json.loads(line.removeprefix("data: ")))

    assert len(frames) >= 1
    assert frames[-1]["status"] == "completed"
    assert frames[-1]["progress"]["percent"] == 100.0
