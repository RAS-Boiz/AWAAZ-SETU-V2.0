"""Map search during a call: Ola Maps Places autocomplete -> one specific spot, or None.

Used by /geo/resolve when the caller's words name no place in our landmark list, or only an
area. A result counts only when it is a specific place (a shop, building, bus stop, ...; not a
locality or a whole road), inside Bengaluru, near the area the caller named, and its name is in
what the caller said. Anything else, a slow answer or an error returns None: the agent then
asks a clarifying question, as it would without the map search.

The API key travels as the `api_key` query parameter (Ola Maps docs, "Authentication"), so
the key is blanked out of httpx's request logs (_HideKey).
"""

import logging
import math
import re
import time
from typing import Any

import httpx
from rapidfuzz import fuzz

from awaaz_contracts.models import PlacePoint
from core_api.settings import settings
from core_api.text import fold

log = logging.getLogger(__name__)


class _HideKey(logging.Filter):
    """httpx logs each request URL at INFO; the Ola key is in it. Blank it out."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if "api_key=" in message:
            record.msg, record.args = re.sub(r"api_key=[^&\s\"']+", "api_key=***", message), ()
        return True


logging.getLogger("httpx").addFilter(_HideKey())

# Tests swap this for httpx.MockTransport.
transport: httpx.AsyncBaseTransport | None = None

# Bengaluru, generously: west, south, east, north.
BOUNDS = (77.30, 12.70, 77.90, 13.25)
# Result types that are an area or a whole road, not a spot an officer can go to.
TOO_BROAD = {
    "locality", "sublocality", "sublocality_level_1", "sublocality_level_2",
    "sublocality_level_3", "neighborhood", "neighbourhood", "political", "postal_code",
    "administrative_area_level_1", "administrative_area_level_2",
    "administrative_area_level_3", "country", "route", "street_address_range", "city",
    "town", "village", "region", "colloquial_area",
}  # fmt: skip
SPOT_ACCURACY_M = 100.0
NAME_MATCH = 70  # rapidfuzz partial ratio between the place's name and the caller's words
CACHE_S = 24 * 3600
_cache: dict[tuple[str, str], tuple[float, PlacePoint | None]] = {}


def distance_m(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _results(data: Any) -> list[dict[str, Any]]:
    if not isinstance(data, dict):
        return []
    for key in ("predictions", "results", "geocodingResults"):
        value = data.get(key)
        if isinstance(value, list):
            return [item for item in value if isinstance(item, dict)]
    return []


def _location(item: dict[str, Any]) -> tuple[float, float] | None:
    geometry = item.get("geometry")
    where = geometry.get("location") if isinstance(geometry, dict) else item.get("location")
    if not isinstance(where, dict):
        return None
    try:
        return float(where["lat"]), float(where["lng"])
    except (KeyError, TypeError, ValueError):
        return None


def _name(item: dict[str, Any]) -> str:
    formatting = item.get("structured_formatting")
    if isinstance(formatting, dict) and formatting.get("main_text"):
        return str(formatting["main_text"])
    return str(item.get("name") or item.get("description") or "").split(",")[0].strip()


def pick(data: Any, said: str, near: tuple[float, float] | None) -> PlacePoint | None:
    """The first result that is a specific spot in Bengaluru, near `near`, named by `said`."""
    heard = fold(said)
    for item in _results(data):
        point = _location(item)
        name = _name(item)
        if point is None or not name:
            continue
        lat, lng = point
        if not (BOUNDS[1] <= lat <= BOUNDS[3] and BOUNDS[0] <= lng <= BOUNDS[2]):
            continue
        types = {str(t).lower() for t in item.get("types") or []}
        if types & TOO_BROAD:
            continue
        if near is not None and distance_m(lat, lng, *near) > settings.ola_maps_max_distance_m:
            continue
        if fuzz.partial_ratio(fold(name), heard) < NAME_MATCH:
            continue  # a suggestion the caller didn't name
        address = str(item.get("description") or item.get("formatted_address") or "")
        return PlacePoint(
            name=name, address=address[:300], lat=lat, lng=lng, accuracy_m=SPOT_ACCURACY_M
        )
    return None


async def find_place(
    said: str, near: tuple[float, float] | None = None, area: str | None = None
) -> PlacePoint | None:
    """A specific spot for the caller's words, or None (no key, nothing found, slow, error)."""
    said = " ".join(said.split())
    if not settings.ola_maps_api_key or not said:
        return None
    query = f"{said}, {area}" if area and fold(area) not in fold(said) else said
    key = (fold(query), f"{near[0]:.3f},{near[1]:.3f}" if near else "")
    cached = _cache.get(key)
    if cached and time.monotonic() - cached[0] < CACHE_S:
        return cached[1]
    params = {"input": f"{query}, Bengaluru", "api_key": settings.ola_maps_api_key}
    if near is not None:
        params["location"] = f"{near[0]},{near[1]}"
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(
            base_url=settings.ola_maps_base_url,
            timeout=settings.ola_maps_timeout_s,
            transport=transport,
        ) as client:
            r = await client.get("/places/v1/autocomplete", params=params)
            if r.status_code == 400 and "location" in params:  # bias not accepted: try without
                del params["location"]
                r = await client.get("/places/v1/autocomplete", params=params)
        ms = (time.perf_counter() - started) * 1000
        if r.status_code != 200:
            log.warning("ola maps: status=%d ms=%.0f", r.status_code, ms)
            return None  # not cached: a rate limit or outage passes
        data = r.json()
    except (httpx.HTTPError, ValueError) as exc:
        log.warning("ola maps failed: %s", type(exc).__name__)
        return None
    point = pick(data, said, near)
    results = _results(data)
    log.info(
        "ola maps: results=%d found=%s ms=%.0f keys=%s",
        len(results),
        point.name if point else None,
        ms,
        sorted(data)[:6] if isinstance(data, dict) and not results else "",
    )
    if len(_cache) >= 2000:
        _cache.pop(min(_cache, key=lambda k: _cache[k][0]))
    _cache[key] = (time.monotonic(), point)
    return point
