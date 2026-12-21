FROM python:3.14.11-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    UV_COMPILE_BYTECODE=1 \
    PATH=/opt/venv/bin:$PATH
RUN pip install --no-cache-dir uv==0.14.0 && useradd --uid 10001 --create-home app \
    && install -d -o app /var/lib/fieldvoice
# The deletion log and recordings. A volume mounted here keeps the owner set above.
ENV DELETION_LOG=/var/lib/fieldvoice/deletions.jsonl RECORDINGS_DIR=/var/lib/fieldvoice/recordings
WORKDIR /app
COPY pyproject.toml uv.lock ./

FROM base AS dev
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen
COPY . .
USER app

# Production image: no development tools.
FROM base AS runtime
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev
COPY . .
# Compiled in advance, so containers start quickly during a deploy or a restart.
RUN python -m compileall -q .
USER app
# The image states its own release, so a deploy can prove which one is answering.
ARG APP_VERSION
ENV APP_VERSION=${APP_VERSION}
CMD ["gunicorn", "config.wsgi", "--bind=0.0.0.0:8000", "--preload", "--workers=2", "--threads=4", "--graceful-timeout=30", "--access-logfile=-"]
