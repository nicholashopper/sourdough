FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app
COPY --from=ghcr.io/astral-sh/uv:0.6 /uv /usr/local/bin/uv

COPY pyproject.toml uv.lock README.md LICENSE BOILERPLATE_VERSION ./
COPY migrations ./migrations
COPY src ./src

RUN uv sync --frozen --no-dev \
    && useradd --create-home --shell /usr/sbin/nologin app \
    && chown -R app:app /app

USER app

EXPOSE 8000
CMD ["sh", "-c", "sd migrate && sd seed --if-empty && exec uvicorn sourdough.surfaces.app:app --host 0.0.0.0 --port 8000"]
