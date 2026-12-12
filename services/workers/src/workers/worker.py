from temporalio.client import Client
from temporalio.worker import Worker

from workers.geocoding import BengaluruGeocoder, NominatimGeocoder
from workers.location_activity import LocationActivity
from workers.settings import settings
from workers.workflows.ticket_lifecycle import TicketLifecycle


async def run_worker(client: Client) -> None:
    geocoder = (
        BengaluruGeocoder()
        if settings.geocoder_provider == "bengaluru"
        else NominatimGeocoder(settings.geocoder_nominatim_url, settings.geocoder_user_agent)
        if settings.geocoder_provider == "nominatim"
        else None
    )
    locations = LocationActivity(settings.database_url, geocoder)
    worker = Worker(
        client,
        task_queue=settings.tickets_task_queue,
        workflows=[TicketLifecycle],
        activities=[locations.geocode_ticket_location],
    )
    await worker.run()
