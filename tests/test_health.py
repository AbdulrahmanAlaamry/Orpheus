import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import create_app


def test_health_check(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "app": "Orpheus",
        "version": "0.1.0",
    }


def test_unhandled_exception_returns_500_and_logs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("DOWNLOAD_DIR", str(tmp_path))
    monkeypatch.setenv("AUTO_UPDATE_ENABLED", "false")
    get_settings.cache_clear()

    test_app = create_app()

    def _boom() -> None:
        raise RuntimeError("secret internal failure")

    test_app.dependency_overrides[get_settings] = _boom

    with caplog.at_level(logging.ERROR, logger="app.core.exceptions"):
        with TestClient(test_app, raise_server_exceptions=False) as test_client:
            response = test_client.get("/health")

    get_settings.cache_clear()

    assert response.status_code == 500
    assert response.json() == {"detail": "Internal server error."}
    assert "Unhandled error on GET /health" in caplog.text
