import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from core_api.db.session import SessionLocal
from core_api.embeddings import embedder
from core_api.modules.auth.api import router as auth_router
from core_api.modules.callbacks.api import router as callbacks_router
from core_api.modules.complaints.api import router as complaints_router
from core_api.modules.geo.api import router as geo_router
from core_api.modules.geo.service import seed_landmarks
from core_api.modules.lifecycle.api import router as lifecycle_router
from core_api.modules.notifications.api import router as notifications_router
from core_api.modules.officers.api import router as officers_router
from core_api.modules.recordings.api import router as recordings_router
from core_api.modules.routing.rules import seed_rules
from core_api.modules.telephony.api import router as telephony_router
from core_api.modules.tickets.api import router as tickets_router
from core_api.modules.understanding.api import router as understanding_router
from core_api.modules.wards import router as wards_router
from core_api.settings import settings

logging.basicConfig(
    level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s"
)

log = logging.getLogger(__name__)


async def seed() -> None:
    """Idempotent seed data: landmarks (CSV) and routing rules for the pilot city."""
    async with SessionLocal() as db, db.begin():
        await seed_landmarks(db, settings.city_id)
        await seed_rules(db, settings.city_id)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    try:
        await seed()
    except Exception:
        log.exception("seeding failed; the API still starts")
    # The embedding model loads in the background; until then grouping is skipped.
    loading = asyncio.create_task(embedder.load_in_background())
    yield
    loading.cancel()


if not settings.core_api_service_token:
    log.error("CORE_API_SERVICE_TOKEN is not set: the voice agent cannot file phone complaints")
if not settings.citizen_data_key:
    log.warning("CITIZEN_DATA_KEY is not set: complaints are filed without a citizen record")

app = FastAPI(title="Awaaz Setu Core API", version="0.2.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,  # explicit origins: required with credentials
    allow_credentials=True,  # the officer session cookie
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(auth_router)
app.include_router(complaints_router)
app.include_router(callbacks_router)
app.include_router(telephony_router)
app.include_router(tickets_router)
app.include_router(lifecycle_router)
app.include_router(notifications_router)
app.include_router(understanding_router)
app.include_router(geo_router)
app.include_router(recordings_router)
app.include_router(wards_router)
app.include_router(officers_router)


@app.get("/healthz")
async def healthz() -> dict[str, bool]:
    return {"ok": True}
