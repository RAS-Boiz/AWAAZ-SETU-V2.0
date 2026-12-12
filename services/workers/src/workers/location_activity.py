from uuid import UUID

import asyncpg
from temporalio import activity

from awaaz_contracts.providers import Geocoder


class LocationActivity:
    def __init__(self, database_url: str, geocoder: Geocoder | None) -> None:
        self.database_url = database_url.replace("postgresql+asyncpg://", "postgresql://", 1)
        self.geocoder = geocoder

    @activity.defn(name="geocode_ticket_location")
    async def geocode_ticket_location(self, ticket_id: str) -> None:
        if self.geocoder is None:
            return

        connection = await asyncpg.connect(self.database_url, timeout=5, command_timeout=5)
        try:
            complaint = await connection.fetchrow(
                """
                SELECT id, ticket_id, location_text
                FROM complaints
                WHERE ticket_id = $1 AND location IS NULL
                  AND location_source = 'none' AND location_text IS NOT NULL
                ORDER BY created_at, id LIMIT 1
                """,
                UUID(ticket_id),
            )
            if complaint is None:
                return
            point = await self.geocoder.geocode(complaint["location_text"])
            if point is None:
                return
            await connection.execute(
                """
                UPDATE complaints
                SET location = ST_SetSRID(ST_MakePoint($1, $2), 4326)::geography,
                    location_source = 'geocoded',
                    location_accuracy_m = $5
                WHERE id = $3 AND location IS NULL AND location_source = 'none'
                  AND location_text = $4
                """,
                point.lng,
                point.lat,
                complaint["id"],
                complaint["location_text"],
                point.accuracy_m,
            )
            # Ticket.location may contain a rough area centre inserted at intake. Replace
            # that fallback with the geocoder result, while never overriding a citizen GPS
            # fix, map pin, or a later officer correction.
            await connection.execute(
                """
                UPDATE tickets AS t
                SET location = ST_SetSRID(ST_MakePoint($1, $2), 4326)::geography
                WHERE t.id = $3
                  AND t.needs_review IS TRUE
                  AND NOT EXISTS (
                      SELECT 1 FROM complaints c
                      WHERE c.ticket_id = t.id AND c.location_source IN ('gps', 'map_pin')
                  )
                """,
                point.lng,
                point.lat,
                complaint["ticket_id"],
            )
        finally:
            await connection.close()
