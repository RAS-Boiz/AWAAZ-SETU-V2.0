"""POST /complaints: one transaction, idempotent, writes to the outbox."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.events import EventEnvelope, EventType
from awaaz_contracts.models import ComplaintCreated, CreateComplaint, LocationSource
from core_api.db.models import CallSession, Complaint, IdempotencyKey, Outbox, Ticket
from core_api.db.session import get_session
from core_api.modules.auth.deps import Reporter, current_reporter

router = APIRouter(tags=["complaints"])

IdemKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=200)]


async def _stored_response(db: AsyncSession, key: str) -> ComplaintCreated | None:
    async with db.begin():
        hit = await db.get(IdempotencyKey, key)
        return ComplaintCreated.model_validate(hit.response) if hit else None


@router.post("/complaints", response_model=ComplaintCreated)
async def create_complaint(
    body: CreateComplaint,
    idempotency_key: IdemKey,
    reporter: Reporter = Depends(current_reporter),
    db: AsyncSession = Depends(get_session),
) -> ComplaintCreated:
    caller_phone = body.caller_phone
    if reporter.kind == "citizen" and reporter.phone:
        # A web complaint is filed under the number the citizen verified, whatever the body
        # says, and its retry key is scoped to that number.
        caller_phone = reporter.phone
        idempotency_key = f"citizen:{reporter.phone}:{idempotency_key}"

    if (cached := await _stored_response(db, idempotency_key)) is not None:
        return cached  # retry -> same answer

    try:
        async with db.begin():  # ONE transaction: ticket + complaint + event + key
            ticket = Ticket(category=body.category.value)
            db.add(ticket)
            await db.flush()  # assigns id and number (eager_defaults)

            location = None
            if body.lat is not None and body.lng is not None:
                location = func.ST_GeogFromText(f"SRID=4326;POINT({body.lng} {body.lat})")

            if reporter.kind == "service" and caller_phone in ("", "unknown"):
                # Vobiz's stream doesn't carry the caller; the answer URL stored it on the session.
                call = await db.get(CallSession, body.session_id)
                caller_phone = (call.caller_phone if call else None) or caller_phone

            complaint = Complaint(
                ticket_id=ticket.id,
                session_id=body.session_id,
                caller_phone=caller_phone,
                transcript=body.transcript,
                lang=body.lang,
                location_text=(body.place_text or "").strip() or None,
                location=location,
                location_source=LocationSource.GPS if location is not None else LocationSource.NONE,
            )
            db.add(complaint)
            await db.flush()

            resp = ComplaintCreated(
                complaint_id=complaint.id,
                ticket_id=ticket.id,
                ticket_number=f"AS-{ticket.number}",
            )
            event = EventEnvelope(
                type=EventType.TICKET_CREATED,
                data={
                    "ticket_id": str(ticket.id),
                    "number": resp.ticket_number,
                    "category": body.category.value,
                },
            )
            db.add(
                Outbox(
                    aggregate_id=str(ticket.id),
                    type=event.type,
                    payload=event.model_dump(mode="json"),
                )
            )
            # The primary key on idempotency_keys makes concurrent identical requests
            # collide here: exactly one commits, the rest roll back everything.
            db.add(IdempotencyKey(key=idempotency_key, response=resp.model_dump(mode="json")))
        return resp
    except IntegrityError:
        pass  # lost the race; the transaction was rolled back

    if (cached := await _stored_response(db, idempotency_key)) is not None:
        return cached
    raise HTTPException(status_code=409, detail="Conflicting request; retry")
