"""Core API tests run against the real Postgres and Redis from docker-compose.

Start them first: `docker compose up -d postgres redis`.

They use their own database (`awaaz_test`) and Redis DB 15, so running the tests never
wipes the data of the local stack.
"""

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

from sqlalchemy.engine import make_url

# Must run before core_api.settings is imported anywhere.
_dev_url = make_url(
    os.environ.get("DATABASE_URL", "postgresql+asyncpg://awaaz:awaaz@localhost:5432/awaaz")
)
TEST_DB = "awaaz_test"
os.environ["DATABASE_URL"] = _dev_url.set(database=TEST_DB).render_as_string(hide_password=False)
os.environ["CORE_API_SERVICE_TOKEN"] = "test-service-token"
os.environ["MESSAGING_PROVIDER"] = "fake"
os.environ["AUTH_OTP_ECHO"] = "true"  # tests read the code from the response
os.environ["CITIZEN_DATA_KEY"] = "q6mOVWeIs3Rr0oyrm1KZ8B-pv8xN6jHQXxS0wq3jmZ0="  # test only

import asyncpg  # noqa: E402
import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from redis.asyncio import Redis  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool  # noqa: E402

from core_api.db.models import Officer, OfficerWard  # noqa: E402
from core_api.db.session import get_session  # noqa: E402
from core_api.embeddings import embedder  # noqa: E402
from core_api.main import app  # noqa: E402
from core_api.modules.auth.security import hash_password  # noqa: E402
from core_api.modules.geo.service import seed_landmarks  # noqa: E402
from core_api.modules.routing.rules import seed_rules  # noqa: E402
from core_api.settings import settings  # noqa: E402

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "alembic.ini"
TEST_REDIS_URL = settings.redis_url.rsplit("/", 1)[0] + "/15"  # separate DB for tests


async def _ensure_test_database() -> None:
    conn = await asyncpg.connect(
        host=_dev_url.host,
        port=_dev_url.port or 5432,
        user=_dev_url.username,
        password=_dev_url.password,
        database=_dev_url.database,
    )
    try:
        exists = await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", TEST_DB)
        if not exists:
            await conn.execute(f'CREATE DATABASE "{TEST_DB}"')
    finally:
        await conn.close()


@pytest.fixture(scope="session", autouse=True)
def migrated_db() -> Iterator[None]:
    asyncio.run(_ensure_test_database())
    cfg = Config(str(ALEMBIC_INI))
    cfg.attributes["configure_logger"] = False
    command.upgrade(cfg, "head")
    asyncio.run(_seed())
    embedder.load()  # real model (cached after the first download, ~240 MB)
    yield


async def _seed() -> None:
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    async with async_sessionmaker(engine)() as db, db.begin():
        await seed_landmarks(db, settings.city_id)
        await seed_rules(db, settings.city_id)
    await engine.dispose()


@pytest.fixture
async def sessionmaker() -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    # NullPool: every test gets its own event loop, so pooled connections can't be reused.
    engine = create_async_engine(settings.database_url, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE missed_calls, notifications, ticket_events, callbacks, ticket_reporters, "
                "complaints, "
                "tickets, outbox, idempotency_keys, "
                "call_sessions, auth_sessions, phone_verifications, officers, bengaluru_wards, "
                "citizens "
                "RESTART IDENTITY CASCADE"
            )
        )
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def client(sessionmaker: async_sessionmaker[AsyncSession]) -> AsyncIterator[AsyncClient]:
    async def _override() -> AsyncIterator[AsyncSession]:
        async with sessionmaker() as s:
            yield s

    app.dependency_overrides[get_session] = _override
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
async def redis() -> AsyncIterator[Redis]:
    r = Redis.from_url(TEST_REDIS_URL, decode_responses=True)
    await r.flushdb()
    yield r
    await r.flushdb()
    await r.aclose()


@pytest.fixture
def count(sessionmaker: async_sessionmaker[AsyncSession]):  # type: ignore[no-untyped-def]
    async def _count(table: str, where: str = "TRUE") -> int:
        async with sessionmaker() as s:
            return int(
                (await s.execute(text(f"SELECT count(*) FROM {table} WHERE {where}"))).scalar_one()
            )

    return _count


OFFICER_EMAIL, OFFICER_PASSWORD = "officer@example.in", "correct horse battery"


@pytest.fixture
def create_officer(sessionmaker: async_sessionmaker[AsyncSession]):  # type: ignore[no-untyped-def]
    async def _create(
        email: str = OFFICER_EMAIL,
        password: str = OFFICER_PASSWORD,
        *,
        active: bool = True,
        role: str = "supervisor",
        wards: tuple[tuple[str, int], ...] = (),
    ) -> None:
        async with sessionmaker() as s, s.begin():
            officer = Officer(
                email=email,
                name="Test Officer",
                password_hash=hash_password(password),
                is_active=active,
                role=role,
            )
            s.add(officer)
            await s.flush()
            s.add_all(OfficerWard(officer_id=officer.id, corporation=c, number=n) for c, n in wards)

    return _create


@pytest.fixture
async def officer(client: AsyncClient, create_officer) -> dict[str, str]:  # type: ignore[no-untyped-def]
    """Signs `client` in as an officer (the session cookie stays on the client)."""
    await create_officer()
    r = await client.post(
        "/auth/officer/login", json={"email": OFFICER_EMAIL, "password": OFFICER_PASSWORD}
    )
    assert r.status_code == 200, r.text
    return dict(r.json())


@pytest.fixture
async def staff(client: AsyncClient, officer: dict[str, str]) -> AsyncClient:
    """`client` signed in as an officer and carrying the voice agent's service token."""
    client.headers["Authorization"] = "Bearer test-service-token"
    return client
