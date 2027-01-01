# Orpheus

[![License: MIT](https://img.shields.io/badge/License-MIT-750014.svg)](LICENSE)
[![Python](https://img.shields.io/badge/Python-2F4A6A?style=flat&logo=Python&labelColor=555&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-3E9285?style=flat&logo=FastAPI&labelColor=555&logoColor=white)](https://fastapi.tiangolo.com/)
[![yt-dlp](https://img.shields.io/badge/yt--dlp-ff0000?logo=youtube&style=flat&labelColor=555&logoColor=white)](https://github.com/yt-dlp/yt-dlp)
[![FFmpeg](https://img.shields.io/badge/FFmpeg-398E3D?logo=ffmpeg&style=flat&labelColor=555&logoColor=white)](https://ffmpeg.org/)
[![Docker](https://img.shields.io/badge/Docker-Ready-2496ED?logo=docker&logoColor=white)](Dockerfile)

Orpheus is a self-hosted YouTube audio and video downloader built with Python, FastAPI, and `yt-dlp`. It replaces ad-heavy, low-bitrate conversion websites with a clean local web app that prioritizes audio/video fidelity, security, and zero-friction usability.

## Features

- **Async download pipeline:** Jobs are queued and processed in the background (`202 Accepted`) with a configurable concurrency cap (`asyncio.Semaphore`).
- **Live progress streaming:** Real-time download progress, smoothed transfer speed, and ETA streamed from `yt-dlp` over Server-Sent Events (`GET /api/v1/jobs/{job_id}/events`), with automatic polling fallback.
- **Format conversion and size estimation:** Supports `MP3`, `M4A`, and `FLAC` audio extraction, plus `MP4` and `MOV` video remuxing with resolution selection and pre-download file size estimates.
- **Cancellable jobs:** Active or queued downloads can be cancelled mid-flight, terminating the underlying subprocess and cleaning up partial files.
- **Built-in `yt-dlp` auto-updater:** Periodically upgrades `yt-dlp[default]` (including `yt-dlp-ejs` for YouTube JavaScript challenges) without restarting FastAPI, protected by an `asyncio.Lock` and active-job checks so updates never interrupt ongoing downloads.
- **Automatic disk cleanup:** Removes expired temporary files on a configurable TTL schedule and sweeps orphaned folders on startup.
- **Zero-build local frontend:** Single-page Vanilla HTML, CSS, and ES Module UI served directly by FastAPI with no external CDNs, inline SVGs, light/dark theme support, and XSS-safe DOM rendering.
- **Containerized deployment:** Non-root Docker image bundling Python 3.13, `ffmpeg`, Deno, and an isolated writable virtual environment so live auto-updates work out of the box.

## Architecture Overview

```text
Browser (Vanilla HTML/CSS/JS served at /)
  |
  |-- POST /api/v1/media/inspect        Metadata, resolutions, estimated sizes
  |-- POST /api/v1/jobs                 Enqueue download job (202 Accepted)
  |-- GET  /api/v1/jobs/{id}/events     Live SSE stream (event: progress)
  |-- GET  /api/v1/jobs/{id}/file       Streaming file download (FileResponse)
  |-- POST /api/v1/jobs/{id}/cancel     Terminate job and remove partial files
  |-- GET  /api/v1/system/updater       Current yt-dlp version and update state
  |-- POST /api/v1/system/updater/run   Trigger on-demand yt-dlp upgrade
  v
FastAPI (Uvicorn ASGI)
  |-- JobManager        In-memory job state, bounded concurrency, SSE pub/sub
  |-- YtDlpService      Subprocess wrapper (yt-dlp + ffmpeg + Deno)
  |-- CleanupService    Startup orphan sweep and periodic TTL file eviction
  |-- UpdaterService    Scheduled and manual yt-dlp[default] upgrades
```

### Design and Security Notes

- **Subprocess isolation over in-process imports:** Running `yt-dlp` as a subprocess allows live upgrades to take effect on the very next job without restarting the server, while isolating timeouts and crashes.
- **Shell injection prevention:** All subprocess calls pass explicit argument lists without a shell and place `--` before user-supplied URLs.
- **URL allowlisting:** Incoming URLs are validated with Pydantic (`HttpUrl`) and restricted to YouTube hosts to prevent SSRF against local or private network addresses.
- **Safe file storage:** Staged files are stored under UUID directories (`downloads/{job_id}/`) rather than user-derived filenames. Sanitized video titles are applied only in the HTTP `Content-Disposition` response header.
- **Self-hosted by design:** Running on a residential IP avoids datacenter IP blocks from YouTube, keeps file transfers instant over loopback, and eliminates the need for user accounts or public exposure.

## Project Structure

```text
Orpheus/
├── app/
│   ├── main.py                  # App factory, lifespan hooks, static mount
│   ├── api/v1/
│   │   ├── media.py             # /api/v1/media/inspect
│   │   ├── jobs.py              # /api/v1/jobs/* (submit, status, SSE, file, cancel)
│   │   └── system.py            # /api/v1/system/updater/*
│   ├── core/
│   │   ├── config.py            # pydantic-settings configuration
│   │   ├── exceptions.py        # Domain exceptions and global HTTP handlers
│   │   └── logging_config.py    # Uvicorn-aligned stdout logging
│   ├── schemas/                 # Pydantic request/response DTOs
│   └── services/
│       ├── ytdlp.py             # yt-dlp inspection, streaming download, size estimation
│       ├── job_manager.py       # Concurrency, SSE subscribers, cancellation
│       ├── cleanup.py           # Orphan and TTL disk cleanup
│       └── updater.py           # Safe yt-dlp[default] auto-updater
├── static/
│   ├── index.html               # Single-page UI
│   ├── styles.css               # Responsive light/dark styling
│   └── app.js                   # REST/SSE client and state management
├── tests/                       # Fast, zero-network pytest suite
├── Dockerfile
├── docker-compose.yaml
├── requirements.txt
├── requirements-dev.txt
└── pytest.ini
```

## Quick Start (Docker)

Prerequisites: [Docker Desktop](https://www.docker.com/products/docker-desktop/) (or Docker Engine with Compose).

```bash
git clone https://github.com/AbdulrahmanAlaamry/Orpheus.git
cd Orpheus
docker compose up --build -d
```

Open `http://127.0.0.1:8000` in your browser. Interactive OpenAPI documentation is available at `http://127.0.0.1:8000/docs`.

Useful Docker commands:

```bash
docker compose logs -f    # Follow application and Uvicorn logs
docker compose down       # Stop and remove the container
```

Tip for desktop use on Windows: create a shortcut targeting `msedge --app=http://127.0.0.1:8000` (or `chrome --app=http://127.0.0.1:8000`) to launch Orpheus in a clean standalone window.

## Local Development (Without Docker)

Prerequisites: Python 3.11+, `ffmpeg`, and a JavaScript runtime supported by `yt-dlp` (Deno or Node.js) on your `PATH`.

```bash
python -m venv .venv
# Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```

## Configuration

All settings can be overridden via environment variables or a local `.env` file:

| Variable | Default | Description |
| --- | --- | --- |
| `APP_NAME` | `Orpheus` | Application name shown in OpenAPI and health responses |
| `APP_VERSION` | `0.1.0` | Application version |
| `LOG_LEVEL` | `INFO` | Logging verbosity (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
| `DOWNLOAD_DIR` | `./downloads` | Staging directory for active and recent jobs |
| `MAX_CONCURRENT_JOBS` | `2` | Maximum simultaneous `yt-dlp` downloads |
| `YT_DLP_PATH` | `yt-dlp` | Path or command name for the `yt-dlp` executable |
| `INSPECT_TIMEOUT_SECONDS` | `30` | Timeout for metadata inspection |
| `DOWNLOAD_TIMEOUT_SECONDS` | `600` | Timeout for a single download/conversion job |
| `FILE_TTL_SECONDS` | `1800` | Retention period (seconds) before finished files are deleted |
| `CLEANUP_INTERVAL_SECONDS` | `300` | Interval (seconds) between cleanup sweeps |
| `AUTO_UPDATE_ENABLED` | `true` | Enable scheduled background `yt-dlp` upgrades |
| `AUTO_UPDATE_INTERVAL_SECONDS` | `86400` | Interval (seconds) between scheduled update checks |

By default, `docker-compose.yaml` binds to `127.0.0.1:8000:8000` (localhost only). If deploying on a home server or Raspberry Pi for access across your local network, change the port mapping to `8000:8000`.

## Testing

The test suite mocks `yt-dlp` and `subprocess` calls using FastAPI `dependency_overrides` and `pytest` fixtures so all tests run locally in under a second with zero network calls.

```bash
python -m pytest -v
```

Test coverage includes health checks, catch-all exception logging, URL validation and SSRF rejection, full job lifecycle and file download sanitization, job cancellation, SSE streaming, TTL/orphan cleanup, updater lock/state transitions, `yt-dlp` progress/size parsing, and static route non-shadowing.
