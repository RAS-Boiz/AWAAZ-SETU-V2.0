from temporalio import workflow


@workflow.defn
class TicketLifecycle:
    """One workflow per ticket, ID `ticket-{id}`.

    Week 1: it only logs. Weeks 5-9 add signals (reporter_joined, status_changed,
    verification_reply), deadline timers, notification activities and appeals.
    """

    @workflow.run
    async def run(self, ticket_id: str) -> str:
        workflow.logger.info("TicketLifecycle started for %s", ticket_id)
        return "created"
