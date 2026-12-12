"""Request dependencies: who is calling?

- Officers: an opaque session token in an httpOnly cookie.
- Citizens: a short-lived bearer token issued after phone verification.
- The voice agent: the shared service token (CORE_API_SERVICE_TOKEN).
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import OfficerRole
from core_api.db.models import AuthSession, Officer
from core_api.db.session import get_session
from core_api.modules.auth.security import token_hash, tokens_equal
from core_api.settings import settings

Authorization = Annotated[str, Header()]


def _unauthorized(detail: str, *, bearer: bool = False) -> HTTPException:
    headers = {"WWW-Authenticate": "Bearer"} if bearer else None
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail=detail, headers=headers)


def bearer_token(authorization: str) -> str | None:
    scheme, _, token = authorization.partition(" ")
    token = token.strip()
    return token if scheme.lower() == "bearer" and token else None


async def current_officer(request: Request, db: AsyncSession = Depends(get_session)) -> Officer:
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        raise _unauthorized("Sign in to continue")
    async with db.begin():
        officer = (
            await db.execute(
                select(Officer)
                .join(AuthSession, AuthSession.officer_id == Officer.id)
                .where(
                    AuthSession.token_hash == token_hash(token),
                    AuthSession.kind == "officer",
                    AuthSession.expires_at > datetime.now(UTC),
                    Officer.is_active.is_(True),
                )
            )
        ).scalar_one_or_none()
    if officer is None:
        raise _unauthorized("Your session has ended. Sign in again")
    return officer


def officer_with_role(*allowed: OfficerRole) -> Callable[..., Awaitable[Officer]]:
    """A dependency: the signed-in officer, if their role is one of `allowed` (else 403)."""

    async def dependency(officer: Officer = Depends(current_officer)) -> Officer:
        if officer.role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Your role cannot do this")
        return officer

    return dependency


# Who works on tickets; ward officers only see their own wards' (tickets/api.py).
ticket_officer = officer_with_role(
    OfficerRole.ADMIN, OfficerRole.SUPERVISOR, OfficerRole.WARD_OFFICER
)
# Who may move a ticket between wards.
ward_supervisor = officer_with_role(OfficerRole.ADMIN, OfficerRole.SUPERVISOR)
# Who calls back citizens the voice agent could not help.
callback_officer = officer_with_role(
    OfficerRole.ADMIN, OfficerRole.SUPERVISOR, OfficerRole.CALLBACK_AGENT
)
admin_officer = officer_with_role(OfficerRole.ADMIN)


async def _citizen_phone(db: AsyncSession, token: str) -> str | None:
    async with db.begin():
        return (
            await db.execute(
                select(AuthSession.phone).where(
                    AuthSession.token_hash == token_hash(token),
                    AuthSession.kind == "citizen",
                    AuthSession.expires_at > datetime.now(UTC),
                )
            )
        ).scalar_one_or_none()


async def current_citizen_phone(
    authorization: Authorization = "", db: AsyncSession = Depends(get_session)
) -> str:
    token = bearer_token(authorization)
    phone = await _citizen_phone(db, token) if token else None
    if phone is None:
        raise _unauthorized("Verify your mobile number to continue", bearer=True)
    return phone


@dataclass(frozen=True)
class Reporter:
    kind: Literal["service", "citizen"]
    phone: str | None = None  # the verified number, for citizens


async def current_reporter(
    authorization: Authorization = "", db: AsyncSession = Depends(get_session)
) -> Reporter:
    """Who may file a complaint: the voice agent (service token) or a verified citizen."""
    token = bearer_token(authorization)
    if token is None:
        raise _unauthorized("Verify your mobile number before filing a complaint", bearer=True)
    service = settings.core_api_service_token
    if service and tokens_equal(token, service):
        return Reporter("service")
    phone = await _citizen_phone(db, token)
    if phone is None:
        raise _unauthorized("Your verification has expired. Verify your number again", bearer=True)
    return Reporter("citizen", phone)


async def any_caller(
    request: Request, authorization: Authorization = "", db: AsyncSession = Depends(get_session)
) -> None:
    """The voice agent (service token), a verified citizen (bearer) or a signed-in officer."""
    if bearer_token(authorization) is not None:
        await current_reporter(authorization, db)
    else:
        await current_officer(request, db)


def is_service_token(authorization: str) -> bool:
    token, service = bearer_token(authorization), settings.core_api_service_token
    return bool(token and service and tokens_equal(token, service))
