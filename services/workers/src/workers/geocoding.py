"""Offline Bengaluru area lookup and an opt-in, rate-limited Nominatim provider."""

import asyncio
import json
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from awaaz_contracts.bengaluru import match_area
from awaaz_contracts.providers import GeocodedPoint


class BengaluruGeocoder:
    async def geocode(self, place_text: str) -> GeocodedPoint | None:
        area = match_area(place_text)
        # These are neighbourhood reference points, not street-level fixes. Keep their
        # uncertainty explicit so downstream maps and ward logic cannot imply precision.
        return GeocodedPoint(lat=area.lat, lng=area.lng, accuracy_m=1_500) if area else None


class NominatimGeocoder:
    """Small-volume OSM geocoder. One process-wide request per second and bounded cache.

    Configure an identifying user agent with a contact before selecting this provider. The
    public endpoint is suitable for a small pilot, not bulk imports or a multi-replica service.
    """

    def __init__(self, endpoint: str, user_agent: str) -> None:
        if not user_agent.strip():
            raise ValueError("GEOCODER_USER_AGENT must identify the operator and contact")
        self.endpoint = endpoint
        self.user_agent = user_agent
        self._lock = asyncio.Lock()
        self._last_request = 0.0
        self._cache: dict[str, tuple[float, GeocodedPoint | None]] = {}

    async def geocode(self, place_text: str) -> GeocodedPoint | None:
        query = " ".join(place_text.split())
        if not query:
            return None
        key = query.casefold()
        cached = self._cache.get(key)
        if cached and time.monotonic() - cached[0] < 86_400:
            return cached[1]
        async with self._lock:
            cached = self._cache.get(key)
            if cached and time.monotonic() - cached[0] < 86_400:
                return cached[1]
            delay = 1.05 - (time.monotonic() - self._last_request)
            if delay > 0:
                await asyncio.sleep(delay)
            point = await asyncio.to_thread(self._lookup, query)
            self._last_request = time.monotonic()
            if len(self._cache) >= 1_000:
                oldest = min(self._cache, key=lambda item: self._cache[item][0])
                del self._cache[oldest]
            self._cache[key] = (time.monotonic(), point)
            return point

    def _lookup(self, query: str) -> GeocodedPoint | None:
        params = urlencode(
            {
                "q": f"{query}, Bengaluru, Karnataka, India",
                "format": "jsonv2",
                "limit": "1",
                "countrycodes": "in",
                "bounded": "1",
                # Bengaluru bounding box: west, north, east, south.
                "viewbox": "77.36,13.18,77.86,12.72",
                "addressdetails": "0",
            }
        )
        request = Request(
            f"{self.endpoint}?{params}", headers={"User-Agent": self.user_agent}
        )
        try:
            with urlopen(request, timeout=8) as response:
                results = json.loads(response.read())
        except (OSError, ValueError, TimeoutError):
            return None
        if not isinstance(results, list) or not results:
            return None
        result = results[0]
        try:
            lat, lng = float(result["lat"]), float(result["lon"])
        except (KeyError, TypeError, ValueError):
            return None
        if not (12.72 <= lat <= 13.18 and 77.36 <= lng <= 77.86):
            return None
        # Nominatim does not provide an accuracy radius. Report a conservative estimate by
        # result type; every such point remains explicitly labelled as geocoded/approximate.
        result_type = str(result.get("type", ""))
        accuracy_m = 200 if result_type in {"road", "house", "building", "bus_stop"} else 1_500
        importance = result.get("importance")
        return GeocodedPoint(
            lat=lat,
            lng=lng,
            accuracy_m=accuracy_m,
            confidence=float(importance) if importance is not None else None,
        )
