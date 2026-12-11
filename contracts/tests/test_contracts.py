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


def test_v1_models_roundtrip() -> None:
    from datetime import UTC, datetime

    from awaaz_contracts.events import TicketPriorityChanged
    from awaaz_contracts.models import (
        GeoResolveResult,
        LandmarkMatch,
        Priority,
        TicketLocationUpdate,
        UnderstandResult,
    )

    u = UnderstandResult(
        category=Category.POTHOLE,
        injury=None,
        landmark_text="mg road",
        summary_en="Pothole near MG Road",
        confidence=0.9,
        method="llm+embed",
        missing_fields=["injury"],
    )
    assert UnderstandResult.model_validate_json(u.model_dump_json()) == u
    g = GeoResolveResult(
        matches=[LandmarkMatch(landmark_id=1, name="X", ward_id="w", lat=1, lng=2, score=90)]
    )
    assert GeoResolveResult.model_validate_json(g.model_dump_json()) == g
    c = ComplaintCreated(
        complaint_id=uuid4(),
        ticket_id=uuid4(),
        ticket_number="AS-1",
        department="Roads",
        deadline_at=datetime.now(UTC),
        priority=Priority.HIGH,
    )
    assert ComplaintCreated.model_validate_json(c.model_dump_json()) == c
    e = TicketPriorityChanged.model_validate({"ticket_id": "t", "from": "normal", "to": "high"})
    assert e.model_dump(by_alias=True)["from"] == "normal"
    TicketLocationUpdate(landmark_id=3)
    TicketLocationUpdate(lat=12.9, lng=77.6)


def test_week1_complaint_payload_still_valid() -> None:
    old = {"session_id": "s", "caller_phone": "+91", "category": "pothole"}
    m = CreateComplaint.model_validate(old)
    assert m.landmark_id is None and m.injury is False and not m.needs_review
    stored = {"complaint_id": str(uuid4()), "ticket_id": str(uuid4()), "ticket_number": "AS-1"}
    assert ComplaintCreated.model_validate(stored).department == ""


def test_ticket_status_transitions() -> None:
    from awaaz_contracts.models import ALLOWED_TRANSITIONS, TicketStatus, can_transition

    assert set(ALLOWED_TRANSITIONS) == set(TicketStatus)
    assert can_transition(TicketStatus.IN_PROGRESS, TicketStatus.RESOLVED)
    assert can_transition(TicketStatus.RESOLVED, TicketStatus.REOPENED)
    assert not can_transition(TicketStatus.NEW, TicketStatus.RESOLVED)  # work must start first
    assert not can_transition(TicketStatus.REJECTED, TicketStatus.REOPENED)


def test_status_change_other_needs_a_note() -> None:
    import pytest
    from pydantic import ValidationError

    from awaaz_contracts.models import StatusChange

    with pytest.raises(ValidationError):
        StatusChange(status="in_progress", note_code="other")
    assert StatusChange(status="in_progress", note_code="other", note="road closed").note
