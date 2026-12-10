"""Landmarks: words a caller says -> a known place with a ward and a map point.

Matching compares the phrase with every alias, in both the original script and a folded Roman
form, with rapidfuzz. A whole transcript can be passed: an alias contained in it scores 100.
"""

import csv
import logging
import time
from dataclasses import dataclass
from pathlib import Path

from rapidfuzz import fuzz
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import DEFAULT_CITY, LandmarkMatch
from core_api.db.models import Landmark
from core_api.text import fold, normalize

log = logging.getLogger(__name__)

SEED_CSV = Path(__file__).with_name("landmarks_bengaluru.csv")
MIN_SCORE = 85.0
AMBIGUITY_POINTS = 5.0
CACHE_SECONDS = 300


@dataclass(frozen=True)
class _Alias:
    raw: str
    folded: str
    size: int  # token count: a longer matched alias is a more specific place


@dataclass(frozen=True)
class CachedLandmark:
    id: int
    name: str
    kind: str
    ward_id: str
    lat: float
    lng: float
    aliases: tuple[_Alias, ...]


def _alias(value: str) -> _Alias:
    raw = normalize(value)
    return _Alias(raw, fold(value), len(raw.split()))


def _score(phrase_raw: str, phrase_folded: str, alias: _Alias) -> float:
    n = len(phrase_raw.split())
    # A phrase shorter than the alias must match it as a whole ("road" is not "Brigade Road");
    # a longer phrase may contain it ("MG Road ke paas gaddha" contains "mg road").
    scorer = fuzz.token_sort_ratio if n < alias.size else fuzz.token_set_ratio
    return max(scorer(phrase_raw, alias.raw), scorer(phrase_folded, alias.folded))


class LandmarkIndex:
    """All landmarks of every city in memory, refreshed every few minutes."""

    def __init__(self) -> None:
        self._by_city: dict[str, list[CachedLandmark]] = {}
        self._loaded_at: float | None = None  # None = never loaded / invalidated

    def invalidate(self) -> None:
        self._loaded_at = None

    async def landmarks(self, db: AsyncSession, city_id: str) -> list[CachedLandmark]:
        # monotonic() counts from boot, so "0" is not "long ago" on a fresh machine.
        if self._loaded_at is None or time.monotonic() - self._loaded_at > CACHE_SECONDS:
            point = func.geometry(Landmark.location)
            rows = await db.execute(
                select(Landmark, func.ST_Y(point), func.ST_X(point)).order_by(Landmark.id)
            )
            by_city: dict[str, list[CachedLandmark]] = {}
            for lm, lat, lng in rows:
                aliases = tuple(_alias(a) for a in {lm.name, *lm.aliases})
                by_city.setdefault(lm.city_id, []).append(
                    CachedLandmark(lm.id, lm.name, lm.kind, lm.ward_id, lat, lng, aliases)
                )
            self._by_city, self._loaded_at = by_city, time.monotonic()
        return self._by_city.get(city_id, [])


index = LandmarkIndex()


def match(phrase: str, landmarks: list[CachedLandmark]) -> list[LandmarkMatch]:
    """Matches scoring >= 85, best first. 0 = unknown, 1 = resolved, 2+ = ask which."""
    raw, folded = normalize(phrase), fold(phrase)
    if not raw:
        return []
    best: dict[int, tuple[float, int, CachedLandmark]] = {}
    for lm in landmarks:
        for alias in lm.aliases:
            score = _score(raw, folded, alias)
            if score >= MIN_SCORE and (score, alias.size) > best.get(lm.id, (0.0, 0, lm))[:2]:
                best[lm.id] = (score, alias.size, lm)
    if not best:
        return []
    ranked = sorted(best.values(), key=lambda x: (-x[0], -x[1]))
    top_score = ranked[0][0]
    close = [x for x in ranked if top_score - x[0] <= AMBIGUITY_POINTS]
    # Among near-equal matches the most specific alias wins ("forum mall koramangala" is
    # Forum Mall, not the Koramangala area); a named landmark beats an area.
    longest = max(size for _, size, _ in close)
    close = [x for x in close if x[1] == longest]
    if any(lm.kind == "landmark" for _, _, lm in close):
        close = [x for x in close if x[2].kind == "landmark"]
    return [
        LandmarkMatch(
            landmark_id=lm.id,
            name=lm.name,
            ward_id=lm.ward_id,
            lat=lm.lat,
            lng=lm.lng,
            score=round(score, 1),
            kind="area" if lm.kind == "area" else "landmark",
        )
        for score, _, lm in close[:3]
    ]


async def resolve(
    db: AsyncSession, phrase: str, city_id: str = DEFAULT_CITY
) -> list[LandmarkMatch]:
    return match(phrase, await index.landmarks(db, city_id))


async def add_alias(db: AsyncSession, landmark_id: int, phrase: str) -> None:
    """Learning: an officer confirmed that `phrase` means this landmark."""
    value = normalize(phrase)
    if not value or len(value) > 200:
        return
    await db.execute(
        text(
            "UPDATE landmarks SET aliases = array_append(aliases, :alias) "
            "WHERE id = :id AND NOT (:alias = ANY(aliases))"
        ),
        {"alias": value, "id": landmark_id},
    )
    index.invalidate()


async def seed_landmarks(db: AsyncSession, city_id: str = DEFAULT_CITY) -> int:
    """Load the CSV: insert new places; for existing ones keep learned aliases (union)."""
    with SEED_CSV.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        aliases = [a.strip() for a in row["aliases"].split("|") if a.strip()]
        await db.execute(
            text(
                """
                INSERT INTO landmarks (city_id, name, kind, aliases, ward_id, location)
                VALUES (:city, :name, :kind, :aliases, :ward,
                        ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography)
                ON CONFLICT (city_id, name) DO UPDATE SET
                    kind = EXCLUDED.kind, ward_id = EXCLUDED.ward_id,
                    location = EXCLUDED.location,
                    aliases = ARRAY(SELECT DISTINCT unnest(landmarks.aliases || EXCLUDED.aliases))
                """
            ),
            {
                "city": city_id,
                "name": row["name"],
                "kind": row["kind"],
                "aliases": aliases,
                "ward": row["ward_id"],
                "lat": float(row["lat"]),
                "lng": float(row["lng"]),
            },
        )
    index.invalidate()
    log.info("landmarks seeded: city=%s rows=%d", city_id, len(rows))
    return len(rows)
