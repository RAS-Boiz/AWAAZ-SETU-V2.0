import uuid

from temporalio import activity
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from awaaz_contracts.events import EventEnvelope
from workers.event_consumers import workflow_starter
from workers.workflows.ticket_lifecycle import TicketLifecycle


async def test_ticket_lifecycle_runs():
    calls = []

    @activity.defn(name="geocode_ticket_location")
    async def geocode_ticket_location(ticket_id: str) -> None:
        calls.append(ticket_id)

    async with await WorkflowEnvironment.start_time_skipping() as env:
        async with Worker(
            env.client,
            task_queue="t",
            workflows=[TicketLifecycle],
            activities=[geocode_ticket_location],
        ):
            result = await env.client.execute_workflow(
                TicketLifecycle.run, "abc", id="ticket-abc", task_queue="t"
            )
            assert result == "created"
            assert calls == ["abc"]


async def test_duplicate_event_starts_one_workflow(monkeypatch):
    monkeypatch.setattr(workflow_starter.settings, "tickets_task_queue", "t2")
    ticket_id = str(uuid.uuid4())
    evt = EventEnvelope(type="TicketCreated", data={"ticket_id": ticket_id})
    async with await WorkflowEnvironment.start_time_skipping() as env:
        # No worker on purpose: the first workflow stays running, so the duplicate collides.
        await workflow_starter.handle_event(env.client, evt)
        await workflow_starter.handle_event(env.client, evt)  # must not raise
        handle = env.client.get_workflow_handle(f"ticket-{ticket_id}")
        desc = await handle.describe()
        assert desc.id == f"ticket-{ticket_id}"
