import json

from awaaz_contracts.events import TICKETS_STREAM, EventEnvelope
from core_api.db.models import Outbox
from core_api.outbox_relay import relay_once


async def test_relay_publishes_and_marks(sessionmaker, redis, count):
    event = EventEnvelope(type="TicketCreated", data={"ticket_id": "t1"})
    async with sessionmaker() as db, db.begin():
        db.add(Outbox(aggregate_id="t1", type=event.type, payload=event.model_dump(mode="json")))

    assert await relay_once(sessionmaker, redis) == 1

    entries = await redis.xrange(TICKETS_STREAM, "-", "+")
    assert len(entries) == 1
    published = EventEnvelope.model_validate(json.loads(entries[0][1]["event"]))
    assert published.event_id == event.event_id
    assert await count("outbox", "published_at IS NULL") == 0

    # Nothing left: a second pass publishes nothing.
    assert await relay_once(sessionmaker, redis) == 0
    assert len(await redis.xrange(TICKETS_STREAM, "-", "+")) == 1


async def test_complaint_to_stream_end_to_end(client, sessionmaker, redis):
    body = {"session_id": "s9", "caller_phone": "+91x", "category": "water"}
    headers = {"Authorization": "Bearer test-service-token", "Idempotency-Key": "e2e"}
    r = await client.post("/complaints", json=body, headers=headers)
    assert await relay_once(sessionmaker, redis) == 1
    [(_, fields)] = await redis.xrange(TICKETS_STREAM, "-", "+")
    evt = EventEnvelope.model_validate_json(fields["event"])
    assert evt.type == "TicketCreated"
    assert evt.data["ticket_id"] == r.json()["ticket_id"]
