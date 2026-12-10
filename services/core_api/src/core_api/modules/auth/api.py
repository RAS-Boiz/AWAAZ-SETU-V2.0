"""Officer sign-in (email + password) and citizen phone verification (SMS code)."""

import logging
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core_api.db.models import AuthSession, Officer, PhoneVerification
from core_api.db.session import get_session
from core_api.modules.auth.deps import current_officer
from core_api.modules.auth.messaging import get_messaging, otp_echo_enabled
from core_api.modules.auth.security import (
    check_password,
    mask_phone,
    new_otp,
    new_token,
    normalize_indian_mobile,
    otp_hash,
    token_hash,
    tokens_equal,
)
from core_api.settings import settings

log = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])


# ---------------------------------------------------------------- officers


class LoginRequest(BaseModel):
    email: str = Field(max_length=320)
    password: str = Field(max_length=1024)


class OfficerOut(BaseModel):
    id: UUID
    email: str
    name: str
    role: str

    @classmethod
    def of(cls, officer: Officer) -> "OfficerOut":
        return cls(id=officer.id, email=officer.email, name=officer.name, role=officer.role)


@router.post("/officer/login", response_model=OfficerOut)
async def officer_login(
    body: LoginRequest, response: Response, db: AsyncSession = Depends(get_session)
) -> OfficerOut:
    now = datetime.now(UTC)
    email = body.email.strip().lower()
    token = new_token()
    async with db.begin():
        officer = (
            await db.execute(select(Officer).where(Officer.email == email).with_for_update())
        ).scalar_one_or_none()
        locked_until = officer.locked_until if officer is not None else None
        locked = locked_until is not None and locked_until > now
        usable = officer if officer is not None and officer.is_active and not locked else None
        ok = await check_password(body.password, usable.password_hash if usable else None)
        if officer is not None and not locked and not ok:
            officer.failed_logins += 1
            if officer.failed_logins >= settings.officer_max_failed_logins:
                officer.locked_until = now + timedelta(minutes=settings.officer_lockout_minutes)
                officer.failed_logins = 0
                log.warning("officer account locked after failed sign-ins: %s", officer.id)
        if ok and officer is not None:
            officer.failed_logins = 0
            officer.locked_until = None
            db.add(
                AuthSession(
                    token_hash=token_hash(token),
                    kind="officer",
                    officer_id=officer.id,
                    created_at=now,
                    expires_at=now + timedelta(hours=settings.officer_session_hours),
                )
            )
    if locked:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed attempts. Try again in a few minutes",
        )
    if not ok or officer is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Email or password is incorrect")
    response.set_cookie(
        settings.session_cookie_name,
        token,
        max_age=settings.officer_session_hours * 3600,
        httponly=True,
        secure=settings.session_cookie_secure,
        samesite="lax",
        domain=settings.session_cookie_domain,
        path="/",
    )
    return OfficerOut.of(officer)


@router.post("/officer/logout", status_code=status.HTTP_204_NO_CONTENT)
async def officer_logout(request: Request, db: AsyncSession = Depends(get_session)) -> Response:
    if token := request.cookies.get(settings.session_cookie_name):
        async with db.begin():
            await db.execute(delete(AuthSession).where(AuthSession.token_hash == token_hash(token)))
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    response.delete_cookie(
        settings.session_cookie_name,
        path="/",
        domain=settings.session_cookie_domain,
        secure=settings.session_cookie_secure,
        httponly=True,
        samesite="lax",
    )
    return response


@router.get("/officer/me", response_model=OfficerOut)
async def officer_me(officer: Officer = Depends(current_officer)) -> OfficerOut:
    return OfficerOut.of(officer)


# ---------------------------------------------------------------- citizens

SMS_TEXT = {
    "hi": "आवाज़ सेतु: आपका सत्यापन कोड {code} है। यह {minutes} मिनट में समाप्त हो जाएगा। "
    "इसे किसी से साझा न करें।",
    "en": "Awaaz Setu: your verification code is {code}. It expires in {minutes} minutes. "
    "Do not share it with anyone.",
}

INVALID_PHONE = "Enter a 10-digit Indian mobile number"


class OtpRequest(BaseModel):
    phone: str = Field(max_length=32)
    language: str = Field(default="en-IN", max_length=16)


class OtpSent(BaseModel):
    phone: str  # masked
    expires_in_s: int
    resend_after_s: int
    dev_code: str | None = None  # only with AUTH_OTP_ECHO and the fake SMS provider


class VerifyRequest(BaseModel):
    phone: str = Field(max_length=32)
    code: str = Field(max_length=16)


class CitizenToken(BaseModel):
    token: str
    phone: str  # masked
    expires_in_s: int


def _too_many(detail: str) -> HTTPException:
    return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail=detail)


@router.post("/citizen/otp", response_model=OtpSent)
async def send_citizen_otp(body: OtpRequest, db: AsyncSession = Depends(get_session)) -> OtpSent:
    phone = normalize_indian_mobile(body.phone)
    if phone is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=INVALID_PHONE)
    now = datetime.now(UTC)
    code = new_otp()
    async with db.begin():
        # One request per number at a time, so the limits below can't be raced.
        await db.execute(select(func.pg_advisory_xact_lock(func.hashtext(phone))))
        sent, last = (
            await db.execute(
                select(func.count(), func.max(PhoneVerification.created_at)).where(
                    PhoneVerification.phone == phone,
                    PhoneVerification.created_at > now - timedelta(hours=1),
                )
            )
        ).one()
        wait = settings.otp_resend_seconds - int((now - last).total_seconds()) if last else 0
        if wait > 0:
            raise _too_many(f"Please wait {wait} seconds before asking for another code")
        if sent >= settings.otp_max_per_hour:
            raise _too_many("Too many codes requested for this number. Try again later")
        await db.execute(
            update(PhoneVerification)
            .where(PhoneVerification.phone == phone, PhoneVerification.consumed_at.is_(None))
            .values(consumed_at=now)
        )
        db.add(
            PhoneVerification(
                phone=phone,
                code_hash=otp_hash(phone, code),
                created_at=now,
                expires_at=now + timedelta(minutes=settings.otp_ttl_minutes),
            )
        )
    template = SMS_TEXT.get(body.language.split("-")[0].lower(), SMS_TEXT["en"])
    await get_messaging().send(
        phone, template.format(code=code, minutes=settings.otp_ttl_minutes), language=body.language
    )
    return OtpSent(
        phone=mask_phone(phone),
        expires_in_s=settings.otp_ttl_minutes * 60,
        resend_after_s=settings.otp_resend_seconds,
        dev_code=code if otp_echo_enabled() else None,
    )


@router.post("/citizen/verify", response_model=CitizenToken)
async def verify_citizen_otp(
    body: VerifyRequest, db: AsyncSession = Depends(get_session)
) -> CitizenToken:
    phone = normalize_indian_mobile(body.phone)
    if phone is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, detail=INVALID_PHONE)
    code = "".join(ch for ch in body.code if ch.isdigit())
    now = datetime.now(UTC)
    token = new_token()
    problem: HTTPException | None = None
    async with db.begin():
        pending = (
            await db.execute(
                select(PhoneVerification)
                .where(PhoneVerification.phone == phone, PhoneVerification.consumed_at.is_(None))
                .order_by(PhoneVerification.created_at.desc())
                .limit(1)
                .with_for_update()
            )
        ).scalar_one_or_none()
        if pending is None or pending.expires_at <= now:
            problem = HTTPException(400, detail="This code has expired. Ask for a new code")
        elif not tokens_equal(pending.code_hash, otp_hash(phone, code)):
            pending.attempts += 1
            left = settings.otp_max_attempts - pending.attempts
            if left <= 0:
                pending.consumed_at = now  # burn it: a new code must be requested
                problem = _too_many("Too many wrong codes. Ask for a new code")
            else:
                problem = HTTPException(400, detail=f"That code is not correct. {left} tries left")
        else:
            pending.consumed_at = now
            db.add(
                AuthSession(
                    token_hash=token_hash(token),
                    kind="citizen",
                    phone=phone,
                    created_at=now,
                    expires_at=now + timedelta(minutes=settings.citizen_session_minutes),
                )
            )
    if problem is not None:
        raise problem
    return CitizenToken(
        token=token, phone=mask_phone(phone), expires_in_s=settings.citizen_session_minutes * 60
    )
