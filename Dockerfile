FROM python:3.13-slim
LABEL authors="Abdulrahman Alaamry"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:$PATH"

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY --from=denoland/deno:bin /deno /usr/local/bin/deno

RUN useradd --create-home --shell /bin/bash orpheus \
    && python -m venv /opt/venv \
    && mkdir -p /app /app/downloads \
    && chown -R orpheus:orpheus /opt/venv /app

WORKDIR /app
USER orpheus

COPY --chown=orpheus:orpheus requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY --chown=orpheus:orpheus app ./app
COPY --chown=orpheus:orpheus static ./static

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health')" || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
