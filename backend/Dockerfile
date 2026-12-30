FROM python:3.13-slim AS base
# Fonts for generated PDFs: Liberation looks like Arial and Times, DejaVu has rarer characters
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core fonts-liberation \
  && rm -rf /var/lib/apt/lists/*
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
RUN pip install --no-cache-dir "uv>=0.9,<1"
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
RUN useradd --uid 1000 app && mkdir -p /data && chown app /data


# The worker also opens websites that show their jobs only in a browser.
FROM base AS worker
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/browsers
RUN apt-get update && apt-get install -y --no-install-recommends libatomic1 \
  && playwright install --with-deps --only-shell chromium && rm -rf /var/lib/apt/lists/*
USER app
CMD ["celery", "-A", "app.worker.main", "worker", "--pool", "threads", "--concurrency", "8"]

FROM base AS web
USER app
EXPOSE 8000
# Client addresses are read from X-Forwarded-For by the app itself (see TRUSTED_PROXY_HOPS).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers"]
