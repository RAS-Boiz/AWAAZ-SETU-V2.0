from uuid import uuid4

from awaaz_contracts.events import EventEnvelope
from awaaz_contracts.models import Category, ComplaintCreated, CreateComplaint, StreamUrl


def test_create_complaint_roundtrip() -> None:
    m = CreateComplaint(session_id="s1", caller_phone="+91x", category=Category.POTHOLE)
    assert CreateComplaint.model_validate_json(m.model_dump_json()) == m


def test_create_complaint_defaults() -> None:
    m = CreateComplaint(session_id="s1", caller_phone="+91x")
    assert m.category is Category.OTHER
    assert m.lang == "hi-IN"


def test_complaint_created_roundtrip() -> None:
    m = ComplaintCreated(complaint_id=uuid4(), ticket_id=uuid4(), ticket_number="AS-1001")
    assert ComplaintCreated.model_validate_json(m.model_dump_json()) == m


def test_stream_url_roundtrip() -> None:
    m = StreamUrl(url="wss://voice.example/ws?session=s&mode=intake")
    assert StreamUrl.model_validate_json(m.model_dump_json()) == m


def test_event_envelope_roundtrip() -> None:
    e = EventEnvelope(type="TicketCreated", data={"ticket_id": "abc"})
    back = EventEnvelope.model_validate_json(e.model_dump_json())
    assert back == e
    assert back.event_id.startswith("evt_")
    assert back.occurred_at.tzinfo is not None
