"""Missed-call intake: reject unanswered, call back, run the usual complaint conversation."""

import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from core_api.modules.missed_calls.service import Missed, next_callback_time, record, run_once
from core_api.modules.notifications import outbound
from core_api.settings import settings

PHONE = "919845012345"  # as Vobiz sends it


@pytest.fixture(autouse=True)
def setup(monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(settings, "outbound_provider", "fake")
    monkeypatch.setattr(settings, "missed_call_start_hour", 0)  # any hour, unless a test says
    monkeypatch.setattr(settings, "missed_call_end_hour", 24)
    outbound.FAKE_CALLS.clear()


def soon() -> datetime:
    return datetime.now(UTC) + timedelta(seconds=2)


async def _miss(client: AsyncClient, phone: str = PHONE, uuid: str = "in-1") -> ET.Element:
    r = await client.post(
        "/telephony/vobiz/missed",
        data={"CallUUID": uuid, "From": phone, "To": "918000000000", "Direction": "inbound"},
    )
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/xml")
    return ET.fromstring(r.text)


async def _status(sessionmaker) -> list[tuple[str, int]]:  # type: ignore[no-untyped-def]
    async with sessionmaker() as db:
        rows = await db.execute(
            text("SELECT status, attempts FROM missed_calls ORDER BY created_at")
        )
        return [(s, a) for s, a in rows]


async def test_a_missed_call_is_rejected_unanswered_and_queued(client, sessionmaker):
    root = await _miss(client)
    # <Hangup> first and alone: Vobiz rejects the call before answering, so it is free.
    assert [child.tag for child in root] == ["Hangup"]
    assert root[0].get("reason") == "busy"
    assert await _status(sessionmaker) == [("pending", 0)]
    async with sessionmaker() as db:
        stored = (await db.execute(text("SELECT phone_enc, phone_last4 FROM missed_calls"))).one()
    assert "9845012345" not in stored.phone_enc and stored.phone_last4 == "2345"


async def test_we_call_back_and_the_citizen_gets_the_complaint_conversation(
    client, sessionmaker, count
):
    await _miss(client)
    async with sessionmaker() as db:
        assert await run_once(db, soon()) == 1
    [call] = outbound.FAKE_CALLS
    assert call.to == PHONE
    missed_id = parse_qs(urlparse(call.answer_url).query)["missed"][0]
    # The citizen picks up: Vobiz fetches the answer URL of our outbound call.
    r = await client.post(
        "/telephony/vobiz/answer",
        params={"missed": missed_id},
        data={"CallUUID": "out-1", "Direction": "outbound", "From": "918000000000", "To": PHONE},
    )
    stream = ET.fromstring(r.text).find("Stream")
    assert stream is not None
    q = parse_qs(urlparse((stream.text or "").strip()).query)
    assert q["mode"] == ["intake"]  # the usual complaint conversation, language menu and all
    session = q["session"][0]
    assert await _status(sessionmaker) == [("delivered", 1)]
    # The complaint will be filed under the citizen's number, not ours.
    assert await count("call_sessions", f"id = '{session}' AND caller_phone = '{PHONE}'") == 1
    async with sessionmaker() as db:
        linked = (await db.execute(text("SELECT session_id FROM missed_calls"))).scalar_one()
    assert linked == session


async def test_ringing_again_while_a_callback_is_queued_adds_nothing(client, sessionmaker):
    await _miss(client, uuid="in-1")
    await _miss(client, uuid="in-2")
    await _miss(client, phone="+91 98450 12345", uuid="in-3")  # same number, other format
    assert await _status(sessionmaker) == [("pending", 0)]


async def test_withheld_or_foreign_numbers_are_still_rejected_but_not_called(client, sessionmaker):
    root = await _miss(client, phone="")
    assert root[0].tag == "Hangup"
    await _miss(client, phone="442071234567")  # a UK number
    await _miss(client, phone="12345")  # a short code
    assert await _status(sessionmaker) == []


async def test_do_not_contact_citizens_are_not_called_back(client, sessionmaker):
    async with sessionmaker() as db, db.begin():
        from core_api.modules.citizens.service import upsert_citizen

        await upsert_citizen(db, PHONE, "hi-IN")
        await db.execute(text("UPDATE citizens SET do_not_contact = true"))
    async with sessionmaker() as db:
        assert await record(db, PHONE, "in-1") == Missed.DO_NOT_CONTACT
    assert await _status(sessionmaker) == []


async def test_an_unanswered_callback_is_retried_then_given_up(client, sessionmaker, monkeypatch):
    monkeypatch.setattr(settings, "missed_call_max_attempts", 2)
    monkeypatch.setattr(settings, "missed_call_retry_minutes", 5)
    await _miss(client)
    now = soon()
    async with sessionmaker() as db:
        assert await run_once(db, now) == 1
    later = now + timedelta(seconds=settings.missed_call_answer_timeout_s + 1)
    async with sessionmaker() as db:
        assert await run_once(db, later) == 0  # unanswered: waits 5 minutes
    assert await _status(sessionmaker) == [("pending", 1)]
    async with sessionmaker() as db:
        assert await run_once(db, later + timedelta(minutes=5)) == 1  # second try
    async with sessionmaker() as db:
        await run_once(db, later + timedelta(minutes=10))
    assert await _status(sessionmaker) == [("failed", 2)]
    assert len(outbound.FAKE_CALLS) == 2
    await _miss(client, uuid="in-2")  # once given up, a new missed call starts afresh
    assert [s for s, _ in await _status(sessionmaker)] == ["failed", "pending"]


async def test_a_provider_error_counts_as_an_attempt(client, sessionmaker, monkeypatch):
    monkeypatch.setattr(settings, "outbound_provider", "nonsense")
    await _miss(client)
    async with sessionmaker() as db:
        assert await run_once(db, soon()) == 0
    assert await _status(sessionmaker) == [("pending", 1)]


async def test_late_night_missed_calls_are_called_back_in_the_morning(
    client, sessionmaker, monkeypatch
):
    monkeypatch.setattr(settings, "missed_call_start_hour", 7)
    monkeypatch.setattr(settings, "missed_call_end_hour", 22)
    night = datetime(2026, 12, 12, 17, 30, tzinfo=UTC)  # 23:00 India time
    assert next_callback_time(night) == datetime(2026, 12, 13, 1, 30, tzinfo=UTC)  # 07:00 IST
    assert next_callback_time(datetime(2026, 12, 12, 6, 0, tzinfo=UTC)) is None  # 11:30 IST
    # The queue stamps a missed call with the real time, so the night is tomorrow's, not a
    # fixed date that passes (this test began failing on 13 Dec 2026).
    tomorrow = datetime.now(UTC).date() + timedelta(days=1)
    night = datetime(tomorrow.year, tomorrow.month, tomorrow.day, 17, 30, tzinfo=UTC)
    await _miss(client)
    async with sessionmaker() as db:
        assert await run_once(db, night) == 0
    assert outbound.FAKE_CALLS == []
    async with sessionmaker() as db:
        assert await run_once(db, night + timedelta(hours=8, minutes=1)) == 1  # 07:01 IST


async def test_no_new_callback_right_after_one_they_answered(client, sessionmaker, monkeypatch):
    monkeypatch.setattr(settings, "missed_call_cooldown_minutes", 10)
    await _miss(client)
    async with sessionmaker() as db:
        await run_once(db, soon())
    async with sessionmaker() as db, db.begin():
        await db.execute(text("UPDATE missed_calls SET status = 'delivered'"))
    async with sessionmaker() as db:
        assert await record(db, PHONE, "in-2", soon()) == Missed.COOLDOWN
    later = datetime.now(UTC) + timedelta(minutes=11)
    async with sessionmaker() as db:
        assert await record(db, PHONE, "in-3", later) == Missed.QUEUED


async def test_at_most_n_missed_calls_a_day_from_one_number(client, sessionmaker, monkeypatch):
    monkeypatch.setattr(settings, "missed_call_daily_limit", 2)
    for i in range(2):
        async with sessionmaker() as db:
            assert await record(db, PHONE, f"in-{i}") == Missed.QUEUED
        async with sessionmaker() as db, db.begin():
            await db.execute(text("UPDATE missed_calls SET status = 'failed'"))
    async with sessionmaker() as db:
        assert await record(db, PHONE, "in-9") == Missed.DAILY_LIMIT


async def test_without_a_citizen_data_key_nothing_is_stored(client, sessionmaker, monkeypatch):
    monkeypatch.setattr(settings, "citizen_data_key", "")
    root = await _miss(client)
    assert root[0].tag == "Hangup"
    assert await _status(sessionmaker) == []


async def test_an_ordinary_call_to_the_main_number_is_unchanged(client):
    r = await client.post("/telephony/vobiz/answer", data={"CallUUID": "vz-1", "From": PHONE})
    assert ET.fromstring(r.text).find("Stream") is not None


# ---------------------------------------------------------------- one number for both
async def _ring(client: AsyncClient, uuid: str = "in-7") -> ET.Element:
    r = await client.post(
        "/telephony/vobiz/answer",
        data={"CallUUID": uuid, "From": PHONE, "To": "918000000000", "Direction": "inbound"},
    )
    return ET.fromstring(r.text)


async def _hangup(client: AsyncClient, uuid: str = "in-7", **params: str) -> None:
    data = {"CallUUID": uuid, "From": PHONE, "Direction": "inbound", **params}
    r = await client.post("/telephony/status", data=data)
    assert r.status_code == 200


async def test_one_number_rings_before_picking_up(client, monkeypatch):
    monkeypatch.setattr(settings, "missed_call_ring_s", 8)
    root = await _ring(client)
    assert [child.tag for child in root] == ["Wait", "Stream"]  # unbilled ringing, then talk
    assert root[0].get("length") == "8"


@pytest.mark.parametrize(
    "ended",
    [
        {"CallStatus": "cancel"},
        {"CallStatus": "completed", "BillDuration": "0"},
        {"CallStatus": "completed", "AnswerTime": ""},
        {"CallStatus": "no-answer", "HangupCause": "No Answer"},
    ],
)
async def test_hanging_up_while_it_rings_is_a_missed_call(client, sessionmaker, monkeypatch, ended):
    monkeypatch.setattr(settings, "missed_call_ring_s", 8)
    await _ring(client)
    await _hangup(client, **ended)
    assert await _status(sessionmaker) == [("pending", 0)]
    async with sessionmaker() as db:
        assert await run_once(db, soon()) == 1
    assert outbound.FAKE_CALLS[0].to == PHONE


async def test_a_call_that_was_answered_is_not_a_missed_call(client, sessionmaker, monkeypatch):
    monkeypatch.setattr(settings, "missed_call_ring_s", 8)
    await _ring(client)
    await _hangup(client, CallStatus="completed", BillDuration="134", Duration="142")
    await _hangup(client, CallStatus="completed", Duration="134")  # no billing fields: not sure
    assert await _status(sessionmaker) == []


async def test_our_own_unanswered_calls_are_not_missed_calls(client, sessionmaker, monkeypatch):
    monkeypatch.setattr(settings, "missed_call_ring_s", 8)
    # A callback or verify call nobody picked up: never reached the answer URL, no session.
    await _hangup(client, uuid="out-9", CallStatus="no-answer", Direction="outbound")
    await _hangup(client, uuid="out-10", CallStatus="no-answer")
    assert await _status(sessionmaker) == []


async def test_with_ringing_off_nothing_changes(client, sessionmaker):
    assert settings.missed_call_ring_s == 0
    root = await _ring(client)
    assert [child.tag for child in root] == ["Stream"]
    await _hangup(client, CallStatus="cancel")
    assert await _status(sessionmaker) == []


async def test_our_callback_answered_does_not_ring_first(client, monkeypatch):
    monkeypatch.setattr(settings, "missed_call_ring_s", 8)
    r = await client.post(
        "/telephony/vobiz/answer",
        data={"CallUUID": "out-1", "Direction": "outbound", "From": "918000000000", "To": PHONE},
    )
    assert [child.tag for child in ET.fromstring(r.text)] == ["Stream"]
