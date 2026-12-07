# Build context: repository root.
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH"
WORKDIR /app

COPY pyproject.toml uv.lock ./
COPY contracts ./contracts
COPY services ./services
RUN uv sync --frozen --no-dev --package voice-agent

EXPOSE 8100
# Week 2+: long graceful-shutdown timeout so live calls can finish during deploys.
CMD ["uvicorn", "voice_agent.app:app", "--host", "0.0.0.0", "--port", "8100", "--timeout-graceful-shutdown", "600"]
