from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import GeoResolveRequest, GeoResolveResult, LandmarkInfo
from core_api.db.session import get_session
from core_api.modules.auth.deps import any_caller, current_officer
from core_api.modules.geo.service import index, resolve
from core_api.settings import settings

router = APIRouter(tags=["geo"])


@router.post("/geo/resolve", response_model=GeoResolveResult, dependencies=[Depends(any_caller)])
async def resolve_route(
    req: GeoResolveRequest, db: AsyncSession = Depends(get_session)
) -> GeoResolveResult:
    return GeoResolveResult(matches=await resolve(db, req.landmark_text, req.city_id))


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
