"""Moves events from the Postgres outbox to Redis Streams (at-least-once delivery).

If Redis accepts an event but the commit then fails, the event is published twice. That is
by design: every consumer must ignore duplicates (the workflow starter does it through the
workflow ID).
"""

import asyncio
import json
import logging

from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from awaaz_contracts.events import TICKETS_STREAM
from core_api.db.models import Outbox
from core_api.db.session import SessionLocal
from core_api.settings import settings

log = logging.getLogger("outbox_relay")

BATCH = 100
IDLE_SLEEP_S = 0.2  # ~200 ms latency when idle
STREAM_MAXLEN = 100_000


async def relay_once(sessionmaker: async_sessionmaker[AsyncSession], redis: Redis) -> int:
    async with sessionmaker() as db, db.begin():
        rows = (
            (
                await db.execute(
                    select(Outbox)
                    .where(Outbox.published_at.is_(None))
                    .order_by(Outbox.id)
                    .limit(BATCH)
                    .with_for_update(skip_locked=True)  # safe with 2+ relay copies
                )
            )
            .scalars()
            .all()
        )
        for row in rows:
            await redis.xadd(
                TICKETS_STREAM,
                {"event": json.dumps(row.payload)},
                maxlen=STREAM_MAXLEN,
                approximate=True,
            )
            row.published_at = func.now()
        return len(rows)


async def main() -> None:
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(message)s")
    redis = Redis.from_url(settings.redis_url, decode_responses=True)
    log.info("outbox relay started")
    backoff = 0.5
    while True:
        try:
            n = await relay_once(SessionLocal, redis)
            backoff = 0.5
            if n:
                log.info("published %d event(s)", n)
            else:
                await asyncio.sleep(IDLE_SLEEP_S)
        except Exception:
            log.exception("relay error; retrying in %.1fs", backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 10)


if __name__ == "__main__":
    asyncio.run(main())
