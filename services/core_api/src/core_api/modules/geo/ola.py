"""Map search during a call: Ola Maps Places autocomplete -> one specific spot, or None.

Used by /geo/resolve when the caller's words name no place in our landmark list, or only an
area. A result counts only when it is a specific place (a shop, building, bus stop, ...; not a
locality or a whole road), inside Bengaluru, near the area the caller named, and the caller
named that place itself. Words that only name the area or the city never count: "garbage in
Marathahalli" must not land on some PG whose address says "Marathahalli" (AS-1031). When the
caller said nothing beyond the area, Ola is not asked at all. Anything else, a slow answer or an
error returns None: the agent then asks a clarifying question, as it would without the map
search.

The API key travels as the `api_key` query parameter (Ola Maps docs, "Authentication"), so
the key is blanked out of httpx's request logs (_HideKey).
"""

import logging
import math
import re
import time
from collections.abc import Iterable, Sequence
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
WORD_MATCH = 85  # rapidfuzz ratio for one word heard vs one word of a place's name
# Words that say nothing about which spot: filler, the complaint itself, the city. Both lists
# are folded like the words they are checked against ("mall" folds to "mal").
FILLER = set(
    """a an the is are was were there here it its this that my our your his her their of in on
    at to for from by with and or near nearby beside behind opposite opp front side next close
    around area areas place location road side lot very big small some one two please sir madam
    ji problem issue complaint garbage waste trash dump pothole potholes hole water leak leakage
    drain drainage sewage light lights streetlight street lamp tree fallen broken dirty smell
    bengaluru bangalore blr karnataka india city""".split()
)
FILLER |= {fold(w) for w in FILLER}
# Kinds of place: a name made only of these ("Restaurant", "Bus Stop") names no single spot.
GENERIC = set(
    """restaurant hotel shop store mall school college hospital clinic temple church mosque
    masjid park garden bus stop stand station metro signal junction circle cross main layout
    nagar colony stage phase block sector apartment apartments pg hostel office bank atm petrol
    bunk pump market bridge flyover gate building tower complex house home""".split()
)
GENERIC |= {fold(w) for w in GENERIC}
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
    """The place's own name: Ola's main text up to the first comma, without "(...)"."""
    formatting = item.get("structured_formatting")
    if isinstance(formatting, dict) and formatting.get("main_text"):
        name = str(formatting["main_text"])
    else:
        name = str(item.get("name") or item.get("description") or "")
    name = re.sub(r"\([^)]*(\)|$)", " ", name.split(",")[0])  # "(...)", even unclosed
    return " ".join(name.split()).strip(" -")


def _same(a: str, b: str) -> bool:
    if len(a) < 4 or len(b) < 4:
        return a == b
    return fuzz.ratio(a, b) >= WORD_MATCH


def _words(text: str, areas: Iterable[str]) -> list[str]:
    """The words of `text` that could name a spot: no filler, no area or city words."""
    area_words = {w for a in areas for w in fold(a).split()}
    return [
        w
        for w in fold(text).split()
        if w not in FILLER
        and not w.isdigit()
        and len(w) > 1
        and not any(_same(w, a) for a in area_words)
    ]


def named(said: str, areas: Sequence[str] = ()) -> list[str]:
    """What the caller said beyond the area: the words a map search can look for."""
    return _words(said, areas)


def _numbers(text: str) -> set[str]:
    return set(re.findall(r"\d+", text))


def _names_it(name: str, said: str, heard: list[str], areas: Sequence[str]) -> bool:
    """The caller said this place's name: its distinctive words (not "mall", "PG", ...), all
    of them, or all but one when they said two or more; and any number in it ("Gate 10",
    "5th Cross") is a number they said. "Forum mall" is not "CaratLane Forum Mall"."""
    own = [w for w in _words(name, areas) if w not in GENERIC]
    if not own or not _numbers(name) <= _numbers(said):
        return False  # only the area, a kind of place, or a number they didn't say
    spoken = sum(1 for w in own if any(_same(w, h) for h in heard))
    unsaid = len(own) - spoken
    return spoken > 0 and (unsaid == 0 or (spoken >= 2 and unsaid == 1))


def pick(
    data: Any, said: str, near: tuple[float, float] | None, areas: Sequence[str] = ()
) -> PlacePoint | None:
    """The first result that is a specific spot in Bengaluru, near `near`, named by `said`."""
    heard = named(said, areas)
    if not heard:
        return None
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
        if not _names_it(name, said, heard, areas):
            continue  # a suggestion the caller didn't name
        address = str(item.get("description") or item.get("formatted_address") or "")
        return PlacePoint(
            name=name, address=address[:300], lat=lat, lng=lng, accuracy_m=SPOT_ACCURACY_M
        )
    return None


async def find_place(
    said: str,
    near: tuple[float, float] | None = None,
    area: str | None = None,
    areas: Sequence[str] = (),
) -> PlacePoint | None:
    """A specific spot for the caller's words, or None (no key, nothing found, slow, error).

    `area` is the area the spot should be in (added to the search); `areas` are any other
    known area names in the answer. Neither counts as naming a spot.
    """
    said = " ".join(said.split())
    known = [a for a in (area, *areas) if a]
    if not settings.ola_maps_api_key or not named(said, known):
        return None  # only an area (or nothing): nothing to look for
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
    point = pick(data, said, near, known)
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
