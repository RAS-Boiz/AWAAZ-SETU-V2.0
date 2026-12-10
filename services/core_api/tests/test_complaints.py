import asyncio
import re

# The voice agent's credentials; conftest sets CORE_API_SERVICE_TOKEN to this value.
SERVICE_AUTH = {"Authorization": "Bearer test-service-token"}


def as_service(idempotency_key: str) -> dict[str, str]:
    return {**SERVICE_AUTH, "Idempotency-Key": idempotency_key}


BODY = {"session_id": "s1", "caller_phone": "+91x", "category": "pothole"}


async def test_creates_ticket_number(client, count):
    r = await client.post("/complaints", json=BODY, headers=as_service("k0"))
    assert r.status_code == 200, r.text
    assert re.fullmatch(r"AS-\d{4,}", r.json()["ticket_number"])
    assert await count("tickets") == 1


async def test_idempotent_create(client, count):
    h = as_service("k1")
    r1 = await client.post("/complaints", json=BODY, headers=h)
    r2 = await client.post("/complaints", json=BODY, headers=h)
    assert r1.status_code == r2.status_code == 200
    assert r1.json() == r2.json()
    assert await count("complaints") == 1


async def test_outbox_written_with_ticket(client, count):
    await client.post("/complaints", json=BODY, headers=as_service("k2"))
    assert await count("outbox", "published_at IS NULL") == 1
    assert await count("outbox", "type = 'TicketCreated'") == 1


async def test_concurrent_same_key(client, count):
    results = await asyncio.gather(
        *[client.post("/complaints", json=BODY, headers=as_service("k3")) for _ in range(10)]
    )
    assert all(r.status_code == 200 for r in results), [r.text for r in results]
    assert len({r.json()["ticket_id"] for r in results}) == 1
    assert await count("tickets") == 1
    assert await count("outbox") == 1


async def test_missing_idempotency_key_rejected(client):
    r = await client.post("/complaints", json=BODY, headers=SERVICE_AUTH)
    assert r.status_code == 422


async def test_list_tickets(client, officer):
    await client.post("/complaints", json=BODY, headers=as_service("k4"))
    r = await client.get("/tickets")
    assert r.status_code == 200
    [t] = r.json()
    assert t["category"] == "pothole" and t["status"] == "new"
    assert (t["lat"], t["lng"], t["location_source"]) == (None, None, "none")


async def test_complaint_location_round_trip(client, officer):
    for key, location in [
        ("gps", {"place_text": "Cubbon Park", "lat": 12.9763, "lng": 77.5929}),
        ("spoken", {"place_text": "Near City Market"}),
    ]:
        response = await client.post("/complaints", json=BODY | location, headers=as_service(key))
        assert response.status_code == 200, response.text

    response = await client.get("/tickets")
    assert response.status_code == 200
    tickets = {ticket["place_text"]: ticket for ticket in response.json()}
    mapped = tickets["Cubbon Park"]
    assert (mapped["lat"], mapped["lng"], mapped["location_source"]) == (12.9763, 77.5929, "gps")
    spoken = tickets["Near City Market"]
    assert (spoken["lat"], spoken["lng"], spoken["location_source"]) == (None, None, "none")


async def test_rejects_incomplete_coordinates(client):
    response = await client.post(
        "/complaints", json=BODY | {"lat": 12.9763}, headers=as_service("partial")
    )
    assert response.status_code == 422


async def test_ticket_filter_returns_only_the_registered_complaint(client, officer):
    first = await client.post("/complaints", json=BODY, headers=as_service("first"))
    await client.post("/complaints", json=BODY, headers=as_service("second"))

    ticket_id = first.json()["ticket_id"]
    response = await client.get("/tickets", params={"ticket_id": ticket_id})
    assert response.status_code == 200
    assert [ticket["id"] for ticket in response.json()] == [ticket_id]


async def test_filing_requires_a_reporter(client, count):
    r = await client.post("/complaints", json=BODY, headers={"Idempotency-Key": "anon"})
    assert r.status_code == 401
    bad = {"Authorization": "Bearer not-the-token", "Idempotency-Key": "bad"}
    assert (await client.post("/complaints", json=BODY, headers=bad)).status_code == 401
    assert await count("complaints") == 0
