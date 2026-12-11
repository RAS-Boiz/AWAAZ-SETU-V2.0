"""Citizens: one row per phone number, without the number in plain text.

`phone_hash` is an HMAC of the normalised number, keyed from CITIZEN_DATA_KEY, so the same
caller always finds the same row but a database leak doesn't reveal numbers. `phone_enc` is
the number encrypted with the same key, for outbound calls.
"""

import hashlib
import hmac
import logging
import uuid
from functools import cache

from cryptography.fernet import Fernet
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from core_api.db.models import Citizen, Complaint
from core_api.modules.auth.security import normalize_indian_mobile
from core_api.settings import settings

log = logging.getLogger(__name__)


class CitizenDataKeyMissing(RuntimeError):
    pass


def enabled() -> bool:
    return bool(settings.citizen_data_key)


@cache
def _keys(raw: str) -> tuple[Fernet, bytes]:
    fernet = Fernet(raw.encode())  # raises ValueError on a malformed key
    hash_key = hmac.new(raw.encode(), b"awaaz:phone-hash", hashlib.sha256).digest()
    return fernet, hash_key


def _fernet_and_hash_key() -> tuple[Fernet, bytes]:
    if not settings.citizen_data_key:
        raise CitizenDataKeyMissing("CITIZEN_DATA_KEY is not set")
    return _keys(settings.citizen_data_key)


def phone_hash(phone: str) -> str:
    return hmac.new(_fernet_and_hash_key()[1], phone.encode(), hashlib.sha256).hexdigest()


def encrypt_phone(phone: str) -> str:
    return _fernet_and_hash_key()[0].encrypt(phone.encode()).decode()


def decrypt_phone(token: str) -> str:
    return _fernet_and_hash_key()[0].decrypt(token.encode()).decode()


async def upsert_citizen(db: AsyncSession, raw_phone: str, lang: str) -> uuid.UUID | None:
    """The citizen for this number, created on first contact. None when the number is not a
    valid Indian mobile or no key is configured. Call inside a transaction."""
    phone = normalize_indian_mobile(raw_phone or "")
    if phone is None or not enabled():
        return None
    values = insert(Citizen).values(
        id=uuid.uuid4(),
        phone_hash=phone_hash(phone),
        phone_enc=encrypt_phone(phone),
        phone_last4=phone[-4:],
        lang=lang,
    )
    stmt = values.on_conflict_do_update(
        index_elements=[Citizen.phone_hash],
        set_={"lang": values.excluded.lang, "last_seen_at": func.now()},
    ).returning(Citizen.id)
    citizen_id: uuid.UUID = (await db.execute(stmt)).scalar_one()
    return citizen_id


async def backfill(db: AsyncSession, batch: int = 500) -> int:
    """Link complaints filed before citizens existed (or while no key was set). Walks the
    unlinked complaints by id, so numbers that aren't Indian mobiles are skipped, not retried.
    Safe to run more than once."""
    if not enabled():
        raise CitizenDataKeyMissing("CITIZEN_DATA_KEY is not set")
    linked = 0
    after: uuid.UUID | None = None
    while True:
        async with db.begin():
            query = (
                select(Complaint.id, Complaint.caller_phone, Complaint.lang)
                .where(Complaint.citizen_id.is_(None))
                .order_by(Complaint.id)
                .limit(batch)
            )
            if after is not None:
                query = query.where(Complaint.id > after)
            rows = (await db.execute(query)).all()
            for complaint_id, phone, lang in rows:
                citizen_id = await upsert_citizen(db, phone, lang)
                if citizen_id is not None:
                    await db.execute(
                        update(Complaint)
                        .where(Complaint.id == complaint_id)
                        .values(citizen_id=citizen_id)
                    )
                    linked += 1
        if len(rows) < batch:
            return linked
        after = rows[-1][0]


def new_key() -> str:
    return Fernet.generate_key().decode()
