"""Contracts v2: complaints are linked to a citizen, whose number is hashed and encrypted."""

from sqlalchemy import select, text

from core_api.db.models import Citizen, Complaint
from core_api.modules.citizens import service
from core_api.settings import settings

SERVICE = {"Authorization": "Bearer test-service-token"}


async def _file(client, session_id: str, phone: str, lang: str = "hi-IN") -> None:  # type: ignore[no-untyped-def]
    body = {"session_id": session_id, "caller_phone": phone, "category": "garbage", "lang": lang}
    r = await client.post(
        "/complaints", json=body, headers={**SERVICE, "Idempotency-Key": f"{session_id}-k"}
    )
    assert r.status_code == 200, r.text


async def test_one_citizen_per_number_and_no_plain_number_stored(client, sessionmaker):
    await _file(client, "cz-1", "+91 98450 12345")
    await _file(client, "cz-2", "09845012345", lang="kn-IN")  # same number, written differently
    async with sessionmaker() as s:
        [citizen] = (await s.execute(select(Citizen))).scalars().all()
        linked = (await s.execute(select(Complaint.citizen_id))).scalars().all()
        raw = (await s.execute(text("SELECT row_to_json(c)::text FROM citizens c"))).scalar_one()
    assert linked == [citizen.id, citizen.id]
    assert "9845012345" not in raw  # neither the hash nor the ciphertext shows the number
    assert citizen.phone_last4 == "2345"
    assert citizen.lang == "kn-IN"  # the language they last used
    assert service.decrypt_phone(citizen.phone_enc) == "+919845012345"


async def test_unknown_caller_gets_no_citizen(client, count):
    await _file(client, "cz-3", "unknown")
    assert await count("citizens") == 0
    assert await count("complaints", "citizen_id IS NULL") == 1


async def test_without_a_key_complaints_still_file_and_backfill_links_them_later(
    client, sessionmaker, count, monkeypatch
):
    monkeypatch.setattr(settings, "citizen_data_key", "")
    await _file(client, "cz-4", "9845011111")
    await _file(client, "cz-5", "not-a-number")
    await _file(client, "cz-6", "9845022222")
    assert await count("citizens") == 0

    monkeypatch.undo()
    async with sessionmaker() as s:
        assert await service.backfill(s, batch=1) == 2  # small batches walk past the bad one
    assert await count("citizens") == 2
    assert await count("complaints", "citizen_id IS NULL") == 1
    async with sessionmaker() as s:
        assert await service.backfill(s) == 0  # running it again changes nothing


async def test_message_templates_are_seeded_in_hindi_and_kannada(count):
    for lang in ("hi-IN", "kn-IN"):
        assert await count("message_templates", f"lang = '{lang}' AND channel = 'voice'") == 3
