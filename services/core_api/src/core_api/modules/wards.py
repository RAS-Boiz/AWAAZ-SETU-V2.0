import json
from typing import Any

from fastapi import APIRouter, Depends, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from core_api.db.models import BengaluruWard
from core_api.db.session import get_session

router = APIRouter(tags=["wards"])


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
