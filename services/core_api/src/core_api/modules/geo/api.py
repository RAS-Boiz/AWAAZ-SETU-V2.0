from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import GeoResolveRequest, GeoResolveResult, LandmarkInfo
from core_api.db.session import get_session
from core_api.modules.auth.deps import any_caller, current_officer
from core_api.modules.geo import ola
from core_api.modules.geo.service import index, resolve
from core_api.settings import settings

router = APIRouter(tags=["geo"])


@router.post("/geo/resolve", response_model=GeoResolveResult, dependencies=[Depends(any_caller)])
async def resolve_route(
    req: GeoResolveRequest, db: AsyncSession = Depends(get_session)
) -> GeoResolveResult:
    """Known places for the words; with `precise`, also a map search when none is exact."""
    matches = await resolve(db, req.landmark_text, req.city_id)
    point = None
    if req.precise and not any(m.kind == "landmark" for m in matches):
        near: tuple[float, float] | None = None
        if req.near_lat is not None and req.near_lng is not None:
            near = (req.near_lat, req.near_lng)
        elif len(matches) == 1:  # the area they named in this answer
            near = (matches[0].lat, matches[0].lng)
        area = req.near_name or (matches[0].name if len(matches) == 1 else None)
        point = await ola.find_place(req.landmark_text, near, area, [m.name for m in matches])
    return GeoResolveResult(matches=matches, point=point)


@router.get(
    "/landmarks", response_model=list[LandmarkInfo], dependencies=[Depends(current_officer)]
)
async def list_landmarks(
    city_id: str | None = None, db: AsyncSession = Depends(get_session)
) -> list[LandmarkInfo]:
    rows = await index.landmarks(db, city_id or settings.city_id)
    return [
        LandmarkInfo(
            id=lm.id,
            name=lm.name,
            kind="area" if lm.kind == "area" else "landmark",
            ward_id=lm.ward_id,
            lat=lm.lat,
            lng=lm.lng,
        )
        for lm in sorted(rows, key=lambda lm: (lm.kind != "landmark", lm.name))
    ]
