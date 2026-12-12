"""What the voice agent needs on a verify call: what to say, and where to send the answer."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import VerifyAnswer, VerifyContext
from core_api.db.session import get_session
from core_api.modules.auth.deps import is_service_token
from core_api.modules.notifications.service import context_for_session, record_response

router = APIRouter(tags=["notifications"])


def _service_only(authorization: Annotated[str, Header()] = "") -> None:
    if not is_service_token(authorization):
        raise HTTPException(status_code=401, detail="Service token required")


Service = [Depends(_service_only)]


@router.get(
    "/notifications/session/{session_id}", response_model=VerifyContext, dependencies=Service
)
async def verify_context(session_id: str, db: AsyncSession = Depends(get_session)) -> VerifyContext:
    async with db.begin():
        context = await context_for_session(db, session_id)
    if context is None:
        raise HTTPException(404, detail="no notification for this call")
    return context


@router.post("/notifications/{notification_id}/response", status_code=204, dependencies=Service)
async def verify_response(
    notification_id: UUID, body: VerifyAnswer, db: AsyncSession = Depends(get_session)
) -> None:
    if not await record_response(db, notification_id, body.response, body.session_id):
        raise HTTPException(404, detail="notification not found")
