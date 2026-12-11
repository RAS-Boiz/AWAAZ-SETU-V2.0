"""Human fallback: the voice agent logs a callback; officers work the list and mark it done."""

from datetime import datetime, timedelta

from core_api.db.models import CallSession

SERVICE = {"Authorization": "Bearer test-service-token"}


async def test_callback_alone_is_idempotent_and_takes_the_sessions_number(
    client, sessionmaker, count
):
    async with sessionmaker() as s, s.begin():
        s.add(CallSession(id="cb-1", caller_phone="+919800000001"))
    body = {"session_id": "cb-1", "caller_phone": "unknown", "reason": "silence"}
    assert (await client.post("/callbacks", json=body, headers=SERVICE)).status_code == 201
    assert (await client.post("/callbacks", json=body, headers=SERVICE)).status_code == 201
    assert await count("callbacks", "session_id = 'cb-1' AND caller_phone = '+919800000001'") == 1


async def test_only_the_voice_agent_logs_callbacks(client, officer):
    body = {"session_id": "cb-x", "reason": "silence"}
    assert (await client.post("/callbacks", json=body)).status_code == 401


async def test_complaint_with_callback_reason_logs_one_linked_to_its_ticket(client, officer):
    body = {
        "session_id": "cb-2",
        "caller_phone": "+919800000002",
        "category": "garbage",
        "transcript": "कचरा ... कुछ समझ नहीं आया",
        "needs_review": True,
        "callback_reason": "not_understood",
    }
    r = await client.post(
        "/complaints", json=body, headers={**SERVICE, "Idempotency-Key": "cb-2-submit"}
    )
    assert r.status_code == 200, r.text
    number = r.json()["ticket_number"]

    r = await client.get("/callbacks")
    assert r.status_code == 200, r.text
    [item] = r.json()
    assert item["ticket_number"] == number
    assert item["reason"] == "not_understood"
    assert item["caller_phone"] == "+919800000002"
    created, due = (datetime.fromisoformat(item[k]) for k in ("created_at", "due_at"))
    assert due - created == timedelta(minutes=30)


async def test_citizens_cannot_ask_for_callbacks_through_complaints(client, count):
    sent = await client.post("/auth/citizen/otp", json={"phone": "9845012345"})
    code = sent.json()["dev_code"]
    verified = await client.post("/auth/citizen/verify", json={"phone": "9845012345", "code": code})
    token = verified.json()["token"]
    body = {"session_id": "web-1", "caller_phone": "x", "callback_reason": "silence"}
    r = await client.post(
        "/complaints",
        json=body,
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": "web-1"},
    )
    assert r.status_code == 200, r.text
    assert await count("callbacks") == 0


async def test_officer_marks_a_callback_done(client, officer, count):
    await client.post(
        "/callbacks", json={"session_id": "cb-3", "reason": "corrections"}, headers=SERVICE
    )
    [item] = (await client.get("/callbacks")).json()
    r = await client.patch(
        f"/callbacks/{item['id']}", json={"status": "done", "note": "spoke to caller"}
    )
    assert r.status_code == 200, r.text
    assert r.json()["done_by"] == "Test Officer"
    assert r.json()["note"] == "spoke to caller"
    assert (await client.get("/callbacks")).json() == []
    done = (await client.get("/callbacks", params={"status": "done"})).json()
    assert [d["session_id"] for d in done] == ["cb-3"]


async def test_callback_list_is_for_officers(client):
    assert (await client.get("/callbacks")).status_code == 401
    assert (await client.get("/callbacks", headers=SERVICE)).status_code == 401
