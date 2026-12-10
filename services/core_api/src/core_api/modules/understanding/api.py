from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import UnderstandRequest, UnderstandResult
from core_api.db.session import get_session
from core_api.modules.auth.deps import any_caller
from core_api.modules.understanding.service import understand

router = APIRouter(tags=["understanding"])


@router.post("/understand", response_model=UnderstandResult, dependencies=[Depends(any_caller)])
async def understand_route(
    req: UnderstandRequest, db: AsyncSession = Depends(get_session)
) -> UnderstandResult:
    return await understand(db, req)
