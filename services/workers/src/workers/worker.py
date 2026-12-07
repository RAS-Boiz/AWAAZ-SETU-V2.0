from temporalio.client import Client
from temporalio.worker import Worker

from workers.settings import settings
from workers.workflows.ticket_lifecycle import TicketLifecycle


async def run_worker(client: Client) -> None:
    worker = Worker(client, task_queue=settings.tickets_task_queue, workflows=[TicketLifecycle])
    await worker.run()
