"""Places verify calls and missed-call callbacks: `python -m core_api.notifier` (one process;
rows are locked, so a second copy would only share the work)."""

import asyncio
import logging

from core_api.db.session import SessionLocal
from core_api.modules.missed_calls import service as missed_calls
from core_api.modules.notifications.service import run_once
from core_api.settings import settings

log = logging.getLogger("core_api.notifier")


async def main() -> None:
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(message)s")
    log.info(
        "notifier started: provider=%s hours=%02d-%02d IST attempts=%d every %d min",
        settings.outbound_provider,
        settings.notify_start_hour,
        settings.notify_end_hour,
        settings.notify_max_attempts,
        settings.notify_retry_minutes,
    )
    log.info(
        "missed-call callbacks: hours=%02d-%02d IST attempts=%d every %d min",
        settings.missed_call_start_hour,
        settings.missed_call_end_hour,
        settings.missed_call_max_attempts,
        settings.missed_call_retry_minutes,
    )
    while True:
        try:
            async with SessionLocal() as db:
                await run_once(db)
        except Exception:
            log.exception("notifier error")
        try:
            async with SessionLocal() as db:
                await missed_calls.run_once(db)
        except Exception:
            log.exception("missed-call callbacks error")
        await asyncio.sleep(settings.notify_poll_s)


if __name__ == "__main__":
    asyncio.run(main())
