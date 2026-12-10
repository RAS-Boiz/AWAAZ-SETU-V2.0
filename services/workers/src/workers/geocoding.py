"""Offline lookup for approximate neighbourhood points in the Bengaluru pilot."""

from awaaz_contracts.bengaluru import match_area
from awaaz_contracts.providers import GeocodedPoint


class BengaluruGeocoder:
    async def geocode(self, place_text: str) -> GeocodedPoint | None:
        area = match_area(place_text)
        return GeocodedPoint(lat=area.lat, lng=area.lng) if area else None
