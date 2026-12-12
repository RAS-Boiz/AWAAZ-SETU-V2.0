"""Day 2: resolving a ticket calls its reporters; their 1 or 2 closes or reopens it."""

import re
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from httpx import AsyncClient

from core_api.modules.notifications import outbound
from core_api.modules.notifications.service import IST, run_once
from core_api.settings import settings

SERVICE = {"Authorization": "Bearer test-service-token"}
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


@pytest.fixture(autouse=True)
def setup(tmp_path, monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(settings, "photos_dir", str(tmp_path))
    monkeypatch.setattr(settings, "outbound_provider", "fake")
    monkeypatch.setattr(settings, "notify_start_hour", 0)  # any hour, except where a test says
    monkeypatch.setattr(settings, "notify_end_hour", 24)
    outbound.FAKE_CALLS.clear()


def soon() -> datetime:
    """Just after the calls were queued (scheduled_at is the database's now())."""
    return datetime.now(UTC) + timedelta(seconds=2)


async def _report(
    client: AsyncClient, session_id: str, phone: str, landmark: int, lang: str = "hi-IN"
) -> str:
    body = {
        "lang": lang,
        "session_id": session_id,
        "caller_phone": phone,
        "category": "pothole",
        "landmark_id": landmark,
        "transcript": "सोनी वर्ल्ड सिग्नल के पास सड़क पर बड़ा गड्ढा है",
    }
    r = await client.post(
        "/complaints", json=body, headers={**SERVICE, "Idempotency-Key": session_id}
    )
    assert r.status_code == 200, r.text
    return str(r.json()["ticket_id"])


async def _resolved_ticket(client: AsyncClient, phones: list[str], lang: str = "hi-IN") -> str:
    landmarks = (await client.get("/landmarks")).json()
    sony = next(x["id"] for x in landmarks if x["name"] == "Sony World Signal")
    tickets = {await _report(client, f"vc-{i}", p, sony, lang) for i, p in enumerate(phones)}
    [ticket] = tickets  # the reports grouped into one ticket
    await client.patch(
        f"/tickets/{ticket}/status", json={"status": "in_progress", "note_code": "work_started"}
    )
    up = await client.post(f"/tickets/{ticket}/photos", files={"file": ("f.jpg", JPEG)})
    r = await client.patch(
        f"/tickets/{ticket}/status",
        json={"status": "resolved", "note_code": "fixed", "photo_key": up.json()["photo_key"]},
    )
    assert r.status_code == 200, r.text
    return ticket


async def _answer(client: AsyncClient, call: outbound.PlacedCall) -> tuple[str, dict]:  # type: ignore[type-arg]
    """Vobiz fetching the answer URL; returns the voice session and what the agent will say."""
    query = parse_qs(urlparse(call.answer_url).query)
    r = await client.post(
        "/telephony/vobiz/answer",
        params={"notification": query["notification"][0]},
        data={
            "CallUUID": call.call_id,
            "Direction": "outbound",
            "From": "918000000000",
            "To": call.to,
        },
    )
    assert r.status_code == 200 and "mode=verify" in r.text, r.text
    found = re.search(r"session=([A-Za-z0-9_]+)", r.text)
    assert found is not None, r.text
    session = found.group(1)
    ctx = await client.get(f"/notifications/session/{session}", headers=SERVICE)
    assert ctx.status_code == 200, ctx.text
    return session, ctx.json()


async def _respond(client: AsyncClient, ctx: dict, session: str, response: str) -> None:  # type: ignore[type-arg]
    r = await client.post(
        f"/notifications/{ctx['notification_id']}/response",
        json={"response": response, "session_id": session},
        headers=SERVICE,
    )
    assert r.status_code == 204, r.text


async def _status(client: AsyncClient, ticket: str) -> str:
    return str((await client.get(f"/tickets/{ticket}")).json()["status"])


async def test_one_citizen_confirms_and_the_ticket_closes(client, officer, sessionmaker, count):
    ticket = await _resolved_ticket(client, ["+919845012345"])
    assert await count("notifications", "status = 'pending'") == 1

    async with sessionmaker() as s:
        assert await run_once(s, now=soon()) == 1
    [call] = outbound.FAKE_CALLS
    assert call.to == "919845012345"

    session, ctx = await _answer(client, call)
    assert ctx["ticket_number"].startswith("AS-") and "{ticket}" in ctx["intro"]
    assert "1 दबाइए" in ctx["question"]
    await _respond(client, ctx, session, "confirmed")
    await _respond(client, ctx, session, "confirmed")  # a retry changes nothing

    assert await _status(client, ticket) == "closed"
    events = (await client.get(f"/tickets/{ticket}/events")).json()
    last = events[-1]
    assert (last["to_status"], last["note_code"], last["actor_kind"]) == (
        "closed",
        "citizens_confirmed",
        "citizen",
    )
    stages = [e["data"].get("stage") for e in events if e["kind"] == "citizen_notified"]
    assert stages == ["queued", "calling", "answered"]


async def test_not_fixed_reopens_at_once_and_stops_the_other_calls(
    client, officer, sessionmaker, count
):
    ticket = await _resolved_ticket(client, ["+919845012345", "+919845099999"])
    assert await count("notifications") == 2
    async with sessionmaker() as s:
        assert await run_once(s, now=soon(), batch=1) == 1  # one call at a time
    session, ctx = await _answer(client, outbound.FAKE_CALLS[0])
    await _respond(client, ctx, session, "disputed")

    assert await _status(client, ticket) == "reopened"
    assert await count("notifications", "status = 'skipped'") == 1
    async with sessionmaker() as s:
        assert await run_once(s, now=soon()) == 0  # the second citizen is not rung
    assert await count("outbox", "type = 'TicketReopened'") == 1


async def test_no_answer_retries_then_gives_up(client, officer, sessionmaker, count, monkeypatch):
    monkeypatch.setattr(settings, "notify_max_attempts", 2)
    ticket = await _resolved_ticket(client, ["+919845012345"])
    now = soon()
    async with sessionmaker() as s:
        assert await run_once(s, now=now) == 1
        now += timedelta(seconds=settings.notify_answer_timeout_s + 1)
        assert await run_once(s, now=now) == 0  # unanswered: next try in 30 minutes
        assert await count("notifications", "status = 'pending'") == 1
        now += timedelta(minutes=settings.notify_retry_minutes)
        assert await run_once(s, now=now) == 1
        now += timedelta(seconds=settings.notify_answer_timeout_s + 1)
        await run_once(s, now=now)
    assert await count("notifications", "status = 'failed' AND attempts = 2") == 1
    assert await _status(client, ticket) == "resolved"  # nobody answered: the officer decides
    assert len(outbound.FAKE_CALLS) == 2


async def test_no_calls_outside_calling_hours(client, officer, sessionmaker, count, monkeypatch):
    monkeypatch.setattr(settings, "notify_start_hour", 9)
    monkeypatch.setattr(settings, "notify_end_hour", 20)
    await _resolved_ticket(client, ["+919845012345"])
    tomorrow = datetime.now(IST).date() + timedelta(days=1)
    late = datetime(tomorrow.year, tomorrow.month, tomorrow.day, 21, 30, tzinfo=IST)
    async with sessionmaker() as s:
        assert await run_once(s, now=late) == 0
    assert outbound.FAKE_CALLS == []
    morning = late.replace(hour=9, minute=0) + timedelta(days=1)
    when = morning.astimezone(UTC).isoformat()
    assert await count("notifications", f"scheduled_at = '{when}'") == 1


async def test_a_ticket_reopened_by_an_officer_is_not_called_about(
    client, officer, sessionmaker, count
):
    ticket = await _resolved_ticket(client, ["+919845012345"])
    await client.patch(
        f"/tickets/{ticket}/status",
        json={"status": "reopened", "note_code": "other", "note": "crew found more damage"},
    )
    async with sessionmaker() as s:
        assert await run_once(s, now=soon()) == 0
    assert await count("notifications", "status = 'skipped'") == 1


async def test_verify_endpoints_need_the_service_token(client):
    assert (await client.get("/notifications/session/x")).status_code == 401
    r = await client.post(
        "/notifications/00000000-0000-0000-0000-000000000000/response",
        json={"response": "confirmed", "session_id": "x"},
    )
    assert r.status_code == 401


async def test_vobiz_refusing_the_call_counts_as_an_attempt(
    client, officer, sessionmaker, count, monkeypatch
):
    await _resolved_ticket(client, ["+919845012345"])

    async def refuse(*_: object) -> str:
        raise outbound.OutboundError("Vobiz refused the call: HTTP 402")

    monkeypatch.setattr("core_api.modules.notifications.service.place_call", refuse)
    async with sessionmaker() as s:
        assert await run_once(s, now=soon()) == 0
    assert await count("notifications", "status = 'pending' AND attempts = 1") == 1


@pytest.mark.parametrize(
    ("lang", "expect", "words"),
    [
        ("ta-IN", "ta-IN", "அழுத்தவும்"),
        ("te-IN", "te-IN", "నొక్కండి"),
        ("en-IN", "en-IN", "press 1"),
        ("kn-IN", "kn-IN", "ಒತ್ತಿ"),
        ("mr-IN", "hi-IN", "1 दबाइए"),  # a language the agent doesn't speak: Hindi
    ],
)
async def test_the_call_is_in_the_language_the_citizen_reported_in(
    client, officer, sessionmaker, lang, expect, words
):
    await _resolved_ticket(client, ["+919845012345"], lang)
    async with sessionmaker() as s:
        assert await run_once(s, now=soon()) == 1
    [call] = outbound.FAKE_CALLS
    _, ctx = await _answer(client, call)
    assert ctx["lang"] == expect and words in ctx["question"]
    assert "{ticket}" in ctx["intro"] and "{department}" in ctx["intro"]
