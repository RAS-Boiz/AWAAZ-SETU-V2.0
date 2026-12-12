"""Call recordings: the voice agent uploads the caller's audio; officers get a 5-minute link.

Staging has no S3, so files live on a volume and links are HMAC-signed by this API (same
shape as a presigned URL: expiry + signature in the query). Swap for S3 presigned URLs later.
"""

import hashlib
import hmac
import re
import time
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import RecordingUrl
from core_api.db.models import Complaint, Officer
from core_api.db.session import get_session
from core_api.modules.auth.deps import is_service_token, ticket_officer
from core_api.modules.tickets.api import recording_path, visible_ticket
from core_api.settings import settings

router = APIRouter(tags=["recordings"])

LINK_SECONDS = 300
MAX_BYTES = 30 * 1024 * 1024  # ~30 minutes of 8 kHz 16-bit audio
_SESSION = re.compile(r"^[A-Za-z0-9_-]{1,100}$")


def _require_token(authorization: str) -> None:
    if not settings.core_api_service_token:
        raise HTTPException(status_code=503, detail="recordings are not configured")
    if not is_service_token(authorization):
        raise HTTPException(status_code=401, detail="invalid token")


def _sign(complaint_id: UUID, expires: int) -> str:
    msg = f"{complaint_id}:{expires}".encode()
    return hmac.new(settings.core_api_service_token.encode(), msg, hashlib.sha256).hexdigest()


@router.put("/recordings/{session_id}", status_code=204)
async def upload(
    session_id: str, request: Request, authorization: Annotated[str, Header()] = ""
) -> None:
    _require_token(authorization)
    if not _SESSION.match(session_id):
        raise HTTPException(status_code=422, detail="bad session id")
    body = await request.body()
    if not body.startswith(b"RIFF") or len(body) > MAX_BYTES:
        raise HTTPException(status_code=422, detail="expected a WAV file under 30 MB")
    path = recording_path(session_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(body)
    tmp.replace(path)


async def _complaint_recording(db: AsyncSession, complaint_id: UUID) -> str:
    complaint = await db.get(Complaint, complaint_id)
    if complaint is None or not recording_path(complaint.session_id).is_file():
        raise HTTPException(status_code=404, detail="no recording")
    return complaint.session_id


@router.get(
    "/recordings/{complaint_id}/url",
    response_model=RecordingUrl,
)
async def signed_url(
    complaint_id: UUID,
    officer: Officer = Depends(ticket_officer),
    db: AsyncSession = Depends(get_session),
) -> RecordingUrl:
    if not settings.core_api_service_token:
        raise HTTPException(status_code=404, detail="recordings are not configured")
    complaint = await db.get(Complaint, complaint_id)
    if complaint is None:
        raise HTTPException(status_code=404, detail="no recording")
    await visible_ticket(db, officer, complaint.ticket_id)
    await _complaint_recording(db, complaint_id)
    expires = int(time.time()) + LINK_SECONDS
    url = (
        f"{settings.public_api_base.rstrip('/')}/recordings/{complaint_id}/audio"
        f"?expires={expires}&sig={_sign(complaint_id, expires)}"
    )
    return RecordingUrl(url=url, expires_at=datetime.fromtimestamp(expires, UTC))


@router.get("/recordings/{complaint_id}/audio")
async def audio(
    complaint_id: UUID, expires: int, sig: str, db: AsyncSession = Depends(get_session)
) -> FileResponse:
    if not settings.core_api_service_token or expires < time.time():
        raise HTTPException(status_code=403, detail="link expired")
    if not hmac.compare_digest(sig, _sign(complaint_id, expires)):
        raise HTTPException(status_code=403, detail="bad signature")
    session_id = await _complaint_recording(db, complaint_id)
    return FileResponse(recording_path(session_id), media_type="audio/wav")
