# Build context: repository root. Also used for the outbox relay and the migrate job.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"
WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY contracts ./contracts
COPY services ./services
RUN uv sync --frozen --no-dev --package core-api

EXPOSE 8000
CMD ["uvicorn", "core_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
