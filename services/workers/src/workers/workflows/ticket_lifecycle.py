from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError


@workflow.defn
class TicketLifecycle:
    """One workflow per ticket, ID `ticket-{id}`.

    Resolve spoken locations after the complaint and its outbox event have committed.
    """

    @workflow.run
    async def run(self, ticket_id: str) -> str:
        workflow.logger.info("TicketLifecycle started for %s", ticket_id)
        if workflow.patched("geocode-ticket-location"):
            try:
                await workflow.execute_activity(
                    "geocode_ticket_location",
                    ticket_id,
                    start_to_close_timeout=timedelta(seconds=20),
                    retry_policy=RetryPolicy(maximum_attempts=3),
                )
            except ActivityError:
                workflow.logger.warning("Location lookup failed for %s", ticket_id)
        return "created"
