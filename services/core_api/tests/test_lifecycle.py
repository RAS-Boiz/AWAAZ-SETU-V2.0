"""Officers move a ticket through its statuses; every step lands in its history and the outbox."""

import pytest
from httpx import AsyncClient

from core_api.settings import settings

SERVICE = {"Authorization": "Bearer test-service-token"}
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64


@pytest.fixture(autouse=True)
def photos_dir(tmp_path, monkeypatch):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(settings, "photos_dir", str(tmp_path))


async def _ticket(client: AsyncClient, session_id: str = "lc-1") -> str:
    body = {"session_id": session_id, "caller_phone": "+919845012345", "category": "garbage"}
    r = await client.post(
        "/complaints", json=body, headers={**SERVICE, "Idempotency-Key": f"{session_id}-k"}
    )
    assert r.status_code == 200, r.text
    return str(r.json()["ticket_id"])


async def _status(client: AsyncClient, ticket: str, **body: str):  # type: ignore[no-untyped-def]
    return await client.patch(f"/tickets/{ticket}/status", json=body)


async def _photo(client: AsyncClient, ticket: str, data: bytes = JPEG):  # type: ignore[no-untyped-def]
    return await client.post(
        f"/tickets/{ticket}/photos", files={"file": ("fixed.jpg", data, "image/jpeg")}
    )


async def test_work_starts_then_resolves_with_a_photo(client, officer, count):
    ticket = await _ticket(client)

    r = await _status(client, ticket, status="in_progress", note_code="crew_assigned")
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "in_progress"

    r = await _status(client, ticket, status="resolved", note_code="fixed")
    assert r.status_code == 422
    assert "photo" in r.json()["detail"]

    up = await _photo(client, ticket)
    assert up.status_code == 201, up.text
    key = up.json()["photo_key"]
    r = await _status(
        client, ticket, status="resolved", note_code="fixed", note="Pit filled", photo_key=key
    )
    assert r.status_code == 200, r.text

    events = (await client.get(f"/tickets/{ticket}/events")).json()
    kinds = [e["kind"] for e in events]
    assert kinds == ["created", "status_changed", "status_changed", "citizen_notified"]
    assert events[-1]["data"]["stage"] == "queued"  # resolving queues the verify calls
    done = events[-2]
    assert (done["from_status"], done["to_status"]) == ("in_progress", "resolved")
    assert done["actor_kind"] == "officer" and done["actor_name"] == "Test Officer"
    assert done["note"] == "Pit filled" and done["has_photo"]

    path = done["photo_url"].split("://", 1)[1].split("/", 1)[1]
    shown = await client.get("/" + path)
    assert shown.status_code == 200 and shown.content == JPEG
    assert (await client.get("/" + path.replace("sig=", "sig=0"))).status_code == 403

    assert await count("outbox", "type = 'TicketStatusChanged'") == 2
    assert await count("outbox", "type = 'TicketResolved'") == 1


async def test_illegal_steps_are_refused(client, officer):
    ticket = await _ticket(client)
    key = (await _photo(client, ticket)).json()["photo_key"]
    r = await _status(client, ticket, status="resolved", note_code="fixed", photo_key=key)
    assert r.status_code == 409  # work never started
    assert (await _status(client, ticket, status="rejected", note_code="duplicate")).is_success
    r = await _status(client, ticket, status="in_progress", note_code="work_started")
    assert r.status_code == 409  # rejected is final


async def test_reopening_writes_a_reopened_event(client, officer, count):
    ticket = await _ticket(client)
    await _status(client, ticket, status="in_progress", note_code="work_started")
    key = (await _photo(client, ticket)).json()["photo_key"]
    await _status(client, ticket, status="resolved", note_code="fixed", photo_key=key)
    r = await _status(client, ticket, status="reopened", note_code="citizens_disputed")
    assert r.status_code == 200, r.text
    assert await count("outbox", "type = 'TicketReopened'") == 1


async def test_photos_must_be_images_of_this_ticket(client, officer):
    first, second = await _ticket(client, "lc-a"), await _ticket(client, "lc-b")
    assert (await _photo(client, first, b"not an image")).status_code == 422
    key = (await _photo(client, first)).json()["photo_key"]
    await _status(client, second, status="in_progress", note_code="work_started")
    r = await _status(client, second, status="resolved", note_code="fixed", photo_key=key)
    assert r.status_code == 422


async def test_other_needs_a_written_note(client, officer):
    ticket = await _ticket(client)
    r = await _status(client, ticket, status="in_progress", note_code="other")
    assert r.status_code == 422


async def test_only_officers_change_status_or_read_history(client):
    ticket = await _ticket(client)
    r = await _status(client, ticket, status="in_progress", note_code="work_started")
    assert r.status_code == 401
    assert (await client.get(f"/tickets/{ticket}/events")).status_code == 401
    assert (await _photo(client, ticket)).status_code == 401


async def test_a_resolved_ticket_does_not_absorb_new_reports(client, officer):
    """A fresh report near a fixed problem starts a new ticket instead of hiding inside it."""
    landmarks = (await client.get("/landmarks")).json()
    sony = next(x["id"] for x in landmarks if x["name"] == "Sony World Signal")

    async def report(session_id: str) -> dict:  # type: ignore[type-arg]
        body = {
            "session_id": session_id,
            "caller_phone": "+919845012345",
            "category": "pothole",
            "landmark_id": sony,
            "transcript": "सोनी वर्ल्ड सिग्नल के पास सड़क पर बड़ा गड्ढा है",
        }
        r = await client.post(
            "/complaints", json=body, headers={**SERVICE, "Idempotency-Key": session_id}
        )
        assert r.status_code == 200, r.text
        return dict(r.json())

    ticket = (await report("lc-g1"))["ticket_id"]
    assert (await report("lc-g2"))["ticket_id"] == ticket  # open: the second report joins
    await _status(client, ticket, status="in_progress", note_code="work_started")
    key = (await _photo(client, ticket)).json()["photo_key"]
    await _status(client, ticket, status="resolved", note_code="fixed", photo_key=key)

    after = await report("lc-g3")
    assert after["ticket_id"] != ticket and after["is_duplicate"] is False
