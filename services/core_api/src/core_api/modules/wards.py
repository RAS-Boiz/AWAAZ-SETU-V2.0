import json
from typing import Any

from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import WardIdentity, WardSource
from core_api.db.models import BengaluruWard
from core_api.db.session import get_session
from core_api.modules.auth.deps import current_officer

router = APIRouter(tags=["wards"])

# A known landmark is one of our own curated points, so the ward it falls in is the ticket's
# ward even right at an edge: junctions and flyovers sit on the roads that divide wards (23
# of the 43 Bengaluru landmarks are within 100 m of one). A supervisor can move the ticket.
LANDMARK_CLEARANCE_M = 0.0

_WARD_AT = text("""
    SELECT corporation, number
    FROM (
        SELECT corporation, number, count(*) OVER () AS matches,
               ST_Distance(geography(ST_Boundary(boundary)), geography(point)) AS clearance
        FROM bengaluru_wards, ST_SetSRID(ST_MakePoint(:lng, :lat), 4326) AS point
        WHERE ST_Covers(boundary, point)
    ) AS found
    WHERE matches = 1 AND clearance >= :clearance
""")


async def ward_at(
    db: AsyncSession, lat: float, lng: float, clearance_m: float = 0.0
) -> tuple[str, int] | None:
    """The one ward containing this point, at least `clearance_m` from its edge."""
    row = (await db.execute(_WARD_AT, {"lat": lat, "lng": lng, "clearance": clearance_m})).first()
    return (row.corporation, row.number) if row else None


async def assign_landmark_wards(db: AsyncSession) -> int:
    """Give tickets filed at a known landmark that landmark's ward (e.g. after an import)."""
    result = await db.execute(
        text("""
            WITH found AS (
                SELECT t.id, w.corporation, w.number
                FROM tickets t
                JOIN landmarks l ON l.id = t.landmark_id AND l.kind = 'landmark'
                CROSS JOIN LATERAL (
                    SELECT corporation, number, count(*) OVER () AS matches,
                           ST_Distance(geography(ST_Boundary(boundary)), t.location)
                               AS clearance
                    FROM bengaluru_wards
                    WHERE ST_Covers(boundary, geometry(t.location))
                ) w
                WHERE t.ward_corporation IS NULL AND t.location IS NOT NULL
                  AND w.matches = 1 AND w.clearance >= :clearance
            )
            UPDATE tickets
            SET ward_corporation = found.corporation, ward_number = found.number,
                ward_source = :source
            FROM found
            WHERE tickets.id = found.id
        """),
        {"clearance": LANDMARK_CLEARANCE_M, "source": WardSource.LANDMARK.value},
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


@router.get(
    "/wards/list", response_model=list[WardIdentity], dependencies=[Depends(current_officer)]
)
async def ward_list(db: AsyncSession = Depends(get_session)) -> list[WardIdentity]:
    """Every ward's name, without boundaries: for pickers."""
    rows = await db.execute(
        select(
            BengaluruWard.corporation,
            BengaluruWard.number,
            BengaluruWard.name,
            BengaluruWard.name_kn,
        ).order_by(BengaluruWard.corporation, BengaluruWard.number)
    )
    return [WardIdentity(corporation=c, number=n, name=name, name_kn=kn) for c, n, name, kn in rows]


@router.get("/wards")
async def list_wards(response: Response, db: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    response.headers["Cache-Control"] = "public, max-age=3600"
    rows = await db.execute(
        select(
            BengaluruWard.corporation,
            BengaluruWard.number,
            BengaluruWard.name,
            BengaluruWard.name_kn,
            BengaluruWard.boundary_version,
            func.ST_AsGeoJSON(BengaluruWard.boundary, 7),
        ).order_by(BengaluruWard.corporation, BengaluruWard.number)
    )
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {
                    "corporation": corporation,
                    "number": number,
                    "name": name,
                    "name_kn": name_kn,
                    "boundary_version": version,
                },
                "geometry": json.loads(geometry),
            }
            for corporation, number, name, name_kn, version, geometry in rows
        ],
    }
