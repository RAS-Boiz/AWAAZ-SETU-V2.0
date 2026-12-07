"""Worker container entry point: Temporal worker + event consumer in one process."""

import asyncio
import logging

from redis.asyncio import Redis
from temporalio.client import Client

from workers.event_consumers.workflow_starter import run_consumer
from workers.settings import settings
from workers.worker import run_worker

log = logging.getLogger("workers")


async def connect_temporal(attempts: int = 30) -> Client:
    """Temporal's dev server can take a few seconds to come up under docker-compose."""
    for i in range(1, attempts + 1):
        try:
            return await Client.connect(
                settings.temporal_address, namespace=settings.temporal_namespace
            )
        except Exception as e:  # noqa: BLE001
            log.warning("temporal not ready (%s/%s): %s", i, attempts, e)
            await asyncio.sleep(2)
    raise RuntimeError(f"could not connect to Temporal at {settings.temporal_address}")


async def main() -> None:
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(message)s")
    client = await connect_temporal()
    # socket_timeout must exceed the consumer's blocking XREADGROUP (5 s).
    redis = Redis.from_url(settings.redis_url, decode_responses=True, socket_timeout=30)
    log.info("workers connected to %s", settings.temporal_address)
    await asyncio.gather(run_worker(client), run_consumer(client, redis))


def run() -> None:
    asyncio.run(main())


if __name__ == "__main__":
    run()
