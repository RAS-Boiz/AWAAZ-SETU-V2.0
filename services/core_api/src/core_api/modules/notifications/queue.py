"""Queueing verify calls when a ticket is resolved (inside the resolving transaction)."""

import uuid

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import (
    NotificationChannel,
    NotificationStatus,
    TemplateKey,
    TicketEventKind,
    TicketStatus,
)
from core_api.db.models import Citizen, Complaint, Notification, Ticket, TicketEvent
from core_api.events import history


async def queue_verify_calls(db: AsyncSession, ticket: Ticket) -> int:
    """One call per citizen who reported the ticket. Returns how many were queued."""
    await db.flush()  # the resolving history row counts towards this round
    round_ = (
        await db.execute(
            select(func.count())
            .select_from(TicketEvent)
            .where(
                TicketEvent.ticket_id == ticket.id,
                TicketEvent.to_status == TicketStatus.RESOLVED.value,
            )
        )
    ).scalar_one()
    citizens = (
        await db.execute(
            select(Citizen.id, Citizen.lang)
            .join(Complaint, Complaint.citizen_id == Citizen.id)
            .where(Complaint.ticket_id == ticket.id, Citizen.do_not_contact.is_(False))
            .distinct()
        )
    ).all()
    for citizen_id, lang in citizens:
        await db.execute(
            insert(Notification)
            .values(
                id=uuid.uuid4(),
                ticket_id=ticket.id,
                citizen_id=citizen_id,
                template_key=TemplateKey.NOTIFY_RESOLVED.value,
                lang=lang,
                channel=NotificationChannel.VOICE.value,
                status=NotificationStatus.PENDING.value,
                attempts=0,
                round=round_,
                dedupe_key=f"verify:{ticket.id}:{citizen_id}:{round_}",
            )
            .on_conflict_do_nothing(index_elements=[Notification.dedupe_key])
        )
    db.add(
        history(
            ticket.id,
            TicketEventKind.CITIZEN_NOTIFIED,
            data={"stage": "queued", "citizens": len(citizens), "round": round_},
        )
    )
    return len(citizens)
