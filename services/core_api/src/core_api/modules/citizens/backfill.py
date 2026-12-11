"""Link old complaints to citizens: `python -m core_api.modules.citizens.backfill`."""

import asyncio

from core_api.db.session import SessionLocal
from core_api.modules.citizens.service import backfill


async def main() -> None:
    async with SessionLocal() as db:
        print(f"linked {await backfill(db)} complaints to citizens")


if __name__ == "__main__":
    asyncio.run(main())
