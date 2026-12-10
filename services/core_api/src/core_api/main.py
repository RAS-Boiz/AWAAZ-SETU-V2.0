import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from core_api.modules.auth.api import router as auth_router
from core_api.modules.complaints.api import router as complaints_router
from core_api.modules.telephony.api import router as telephony_router
from core_api.modules.tickets.api import router as tickets_router
from core_api.settings import settings

logging.basicConfig(
    level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s %(message)s"
)

log = logging.getLogger(__name__)
if not settings.core_api_service_token:
    log.error("CORE_API_SERVICE_TOKEN is not set: the voice agent cannot file phone complaints")

app = FastAPI(title="Awaaz Setu Core API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,  # explicit origins: required with credentials
    allow_credentials=True,  # the officer session cookie
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(auth_router)
app.include_router(complaints_router)
app.include_router(telephony_router)
app.include_router(tickets_router)


@app.get("/healthz")
async def healthz() -> dict[str, bool]:
    return {"ok": True}
