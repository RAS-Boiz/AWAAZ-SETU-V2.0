"""Redis Streams consumer group `workflow-starter`: turns ticket events into Temporal workflows.

Events can arrive more than once (the outbox is at-least-once). The workflow ID is derived
from the ticket ID, so a duplicate event is rejected by Temporal and each ticket gets
exactly one workflow.
"""

import asyncio
import logging
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import ResponseError
from temporalio.client import Client
from temporalio.exceptions import WorkflowAlreadyStartedError

from awaaz_contracts.events import TICKETS_STREAM, EventEnvelope, EventType
from workers.settings import settings
from workers.workflows.ticket_lifecycle import TicketLifecycle

log = logging.getLogger(__name__)

GROUP = "workflow-starter"


def workflow_id(ticket_id: str) -> str:
    return f"ticket-{ticket_id}"


async def ensure_group(redis: Redis) -> None:
    try:
        await redis.xgroup_create(TICKETS_STREAM, GROUP, id="0", mkstream=True)
    except ResponseError as e:
        if "BUSYGROUP" not in str(e):
            raise


async def handle_event(client: Client, evt: EventEnvelope) -> None:
    if evt.type != EventType.TICKET_CREATED:
        return
    ticket_id = str(evt.data["ticket_id"])
    try:
        await client.start_workflow(
            TicketLifecycle.run,
            ticket_id,
            id=workflow_id(ticket_id),  # duplicate event -> same ID -> rejected
            task_queue=settings.tickets_task_queue,
        )
        log.info("started workflow %s", workflow_id(ticket_id))
    except WorkflowAlreadyStartedError:
        log.info("workflow %s already exists; duplicate event ignored", workflow_id(ticket_id))


async def process_batch(redis: Redis, client: Client, batches: Any) -> int:
    """`batches` is XREADGROUP output: a list of (stream, messages) pairs (RESP2) or a
    dict of stream -> messages (RESP3)."""
    handled = 0
    pairs = batches.items() if isinstance(batches, dict) else (batches or [])
    for _stream, messages in pairs:
        for msg_id, fields in messages:
            try:
                await handle_event(client, EventEnvelope.model_validate_json(fields["event"]))
            except Exception:
                # Leave it un-acked: it stays in the pending list and is retried on restart.
                # Week 9-10: XAUTOCLAIM + dead-letter stream after N attempts.
                log.exception("failed to handle message %s", msg_id)
                continue
            await redis.xack(TICKETS_STREAM, GROUP, msg_id)
            handled += 1
    return handled


BLOCK_MS = 5000  # the Redis client's socket_timeout must be longer than this


async def run_consumer(client: Client, redis: Redis) -> None:
    consumer = settings.consumer_name
    backoff = 0.5
    log.info("workflow-starter consuming %s as %s", TICKETS_STREAM, consumer)
    while True:
        try:
            await ensure_group(redis)
            # Drain anything this consumer read but never acked (crash mid-batch, or a
            # message whose handling failed), then block for new messages.
            pending = await redis.xreadgroup(GROUP, consumer, {TICKETS_STREAM: "0"}, count=100)
            await process_batch(redis, client, pending)
            batches = await redis.xreadgroup(
                GROUP, consumer, {TICKETS_STREAM: ">"}, count=10, block=BLOCK_MS
            )
            await process_batch(redis, client, batches)
            backoff = 0.5
        except Exception:
            log.exception("consumer error; retrying in %.1fs", backoff)
            await asyncio.sleep(backoff)
            backoff = min(backoff * 2, 10)
