from fastapi.testclient import TestClient


def test_root_serves_frontend_index_html(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert '<link rel="stylesheet" href="/styles.css">' in response.text
    assert '<script type="module" src="/app.js"></script>' in response.text


def test_static_assets_are_served_and_sse_event_contract_matches(client: TestClient) -> None:
    css_resp = client.get("/styles.css")
    assert css_resp.status_code == 200
    assert "text/css" in css_resp.headers["content-type"]

    js_resp = client.get("/app.js")
    assert js_resp.status_code == 200
    assert "javascript" in js_resp.headers["content-type"]
    # Backend emits named `event: progress` SSE frames; ensure listener matches
    assert 'addEventListener("progress"' in js_resp.text


def test_static_mount_does_not_shadow_api_health_or_docs(client: TestClient) -> None:
    assert client.get("/health").status_code == 200
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").status_code == 200
    assert client.get("/api/v1/system/updater").status_code == 200
    assert client.get("/api/v1/jobs/missing").status_code == 404
