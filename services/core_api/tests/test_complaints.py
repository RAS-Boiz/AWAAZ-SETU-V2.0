import asyncio
import re

BODY = {"session_id": "s1", "caller_phone": "+91x", "category": "pothole"}


async def test_creates_ticket_number(client, count):
    r = await client.post("/complaints", json=BODY, headers={"Idempotency-Key": "k0"})
    assert r.status_code == 200, r.text
    assert re.fullmatch(r"AS-\d{4,}", r.json()["ticket_number"])
    assert await count("tickets") == 1


async def test_idempotent_create(client, count):
    h = {"Idempotency-Key": "k1"}
    r1 = await client.post("/complaints", json=BODY, headers=h)
    r2 = await client.post("/complaints", json=BODY, headers=h)
    assert r1.status_code == r2.status_code == 200
    assert r1.json() == r2.json()
    assert await count("complaints") == 1


async def test_outbox_written_with_ticket(client, count):
    await client.post("/complaints", json=BODY, headers={"Idempotency-Key": "k2"})
    assert await count("outbox", "published_at IS NULL") == 1
    assert await count("outbox", "type = 'TicketCreated'") == 1


async def test_concurrent_same_key(client, count):
    results = await asyncio.gather(
        *[
            client.post("/complaints", json=BODY, headers={"Idempotency-Key": "k3"})
            for _ in range(10)
        ]
    )
    assert all(r.status_code == 200 for r in results), [r.text for r in results]
    assert len({r.json()["ticket_id"] for r in results}) == 1
    assert await count("tickets") == 1
    assert await count("outbox") == 1


async def test_missing_idempotency_key_rejected(client):
    r = await client.post("/complaints", json=BODY)
    assert r.status_code == 422


async def test_list_tickets(client):
    await client.post("/complaints", json=BODY, headers={"Idempotency-Key": "k4"})
    r = await client.get("/tickets")
    assert r.status_code == 200
    [t] = r.json()
    assert t["category"] == "pothole" and t["status"] == "new"
    assert (t["lat"], t["lng"], t["location_source"]) == (None, None, "none")


async def test_complaint_location_round_trip(client):
    for key, location in [
        ("gps", {"place_text": "Cubbon Park", "lat": 12.9763, "lng": 77.5929}),
        ("spoken", {"place_text": "Near City Market"}),
    ]:
        response = await client.post(
            "/complaints", json=BODY | location, headers={"Idempotency-Key": key}
        )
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
        "/complaints", json=BODY | {"lat": 12.9763}, headers={"Idempotency-Key": "partial"}
    )
    assert response.status_code == 422


async def test_ticket_filter_returns_only_the_registered_complaint(client):
    first = await client.post("/complaints", json=BODY, headers={"Idempotency-Key": "first"})
    await client.post("/complaints", json=BODY, headers={"Idempotency-Key": "second"})

    ticket_id = first.json()["ticket_id"]
    response = await client.get("/tickets", params={"ticket_id": ticket_id})
    assert response.status_code == 200
    assert [ticket["id"] for ticket in response.json()] == [ticket_id]
