.PHONY: up down infra test lint fmt fake-call logs

up:            ## whole stack
	docker compose up -d --build

down:
	docker compose down

infra:         ## only what the tests need
	docker compose up -d --build --wait postgres redis

test: infra
	uv run pytest -q

lint:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy contracts/src services/core_api/src services/workers/src services/voice_agent/src

fmt:
	uv run ruff check --fix .
	uv run ruff format .

fake-call:     ## pretend to be Exotel against the local stack
	uv run python -m voice_agent.fake_exotel "ws://localhost:8100/ws?session=sess_$$(date +%s)&mode=intake"

logs:
	docker compose logs -f core_api outbox_relay workers voice_agent
