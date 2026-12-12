"""Officer accounts for admins: who has which role and covers which wards."""

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import OfficerRole, OfficerUpdate, OfficerView, WardIdentity
from core_api.db.models import AuthSession, BengaluruWard, Officer, OfficerWard
from core_api.db.session import get_session
from core_api.modules.auth.deps import admin_officer

router = APIRouter(tags=["officers"])


async def officer_views(db: AsyncSession, officers: list[Officer]) -> list[OfficerView]:
    """Officers with their wards, named from the installed ward boundaries."""
    rows = await db.execute(
        select(
            OfficerWard.officer_id,
            OfficerWard.corporation,
            OfficerWard.number,
            func.coalesce(BengaluruWard.name, ""),
            func.coalesce(BengaluruWard.name_kn, ""),
        )
        .outerjoin(
            BengaluruWard,
            (BengaluruWard.corporation == OfficerWard.corporation)
            & (BengaluruWard.number == OfficerWard.number),
        )
        .where(OfficerWard.officer_id.in_([o.id for o in officers]))
        .order_by(OfficerWard.corporation, OfficerWard.number)
    )
    wards: dict[uuid.UUID, list[WardIdentity]] = {}
    for officer_id, corporation, number, name, name_kn in rows:
        wards.setdefault(officer_id, []).append(
            WardIdentity(corporation=corporation, number=number, name=name, name_kn=name_kn)
        )
    return [
        OfficerView(
            id=o.id,
            email=o.email,
            name=o.name,
            role=OfficerRole(o.role),
            is_active=o.is_active,
            wards=wards.get(o.id, []),
        )
        for o in officers
    ]


async def officer_view(db: AsyncSession, officer: Officer) -> OfficerView:
    return (await officer_views(db, [officer]))[0]


@router.get("/officers", response_model=list[OfficerView])
async def list_officers(
    _: Officer = Depends(admin_officer), db: AsyncSession = Depends(get_session)
) -> list[OfficerView]:
    officers = list((await db.execute(select(Officer).order_by(Officer.name))).scalars())
    return await officer_views(db, officers)


@router.patch("/officers/{officer_id}", response_model=OfficerView)
async def update_officer(
    officer_id: uuid.UUID,
    body: OfficerUpdate,
    admin: Officer = Depends(admin_officer),
    db: AsyncSession = Depends(get_session),
) -> OfficerView:
    async with db.begin():
        officer = await db.get(Officer, officer_id, with_for_update=True)
        if officer is None:
            raise HTTPException(404, detail="officer not found")
        if body.role is not None and body.role != officer.role:
            if officer.id == admin.id:
                raise HTTPException(409, detail="You cannot change your own role")
            officer.role = body.role.value
            # A new role takes effect at the next sign-in, not mid-session.
            await db.execute(delete(AuthSession).where(AuthSession.officer_id == officer.id))
        if body.wards is not None:
            wanted = {(w.corporation, w.number) for w in body.wards}
            known: set[tuple[str, int]] = set()
            if wanted:
                rows = await db.execute(
                    select(BengaluruWard.corporation, BengaluruWard.number).where(
                        tuple_(BengaluruWard.corporation, BengaluruWard.number).in_(wanted)
                    )
                )
                known = {(c, n) for c, n in rows}
            if unknown := sorted(wanted - known):
                listed = ", ".join(f"{c} {n}" for c, n in unknown)
                raise HTTPException(422, detail=f"Unknown wards: {listed}")
            await db.execute(delete(OfficerWard).where(OfficerWard.officer_id == officer.id))
            db.add_all(
                OfficerWard(officer_id=officer.id, corporation=c, number=n)
                for c, n in sorted(wanted)
            )
        await db.flush()
        return await officer_view(db, officer)
