"""Routing: every complaint reaches a department with a deadline.

Rules are looked up most-specific first (this ward, then any ward). The seed below is the
Bengaluru pilot's starting point; departments and deadlines need sign-off from the city.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from awaaz_contracts.models import DEFAULT_CITY, Category
from core_api.db.models import RoutingRule


@dataclass(frozen=True)
class Route:
    department: str
    officer_title: str
    deadline_days: int
    deadline_days_if_injury: int

    def deadline(self, start: datetime, injury: bool) -> datetime:
        days = self.deadline_days_if_injury if injury else self.deadline_days
        return start + timedelta(days=days)


# category -> (department, officer title, deadline days, deadline days if someone was hurt)
SEED: dict[Category, Route] = {
    Category.POTHOLE: Route("Roads", "Assistant Executive Engineer (Roads)", 7, 2),
    Category.WATER: Route("Water Supply (BWSSB)", "Assistant Executive Engineer (BWSSB)", 3, 1),
    Category.GARBAGE: Route("Solid Waste Management", "Health Inspector (SWM)", 2, 1),
    Category.STREETLIGHT: Route("Electrical", "Assistant Engineer (Electrical)", 5, 2),
    Category.DRAIN: Route("Storm Water Drains", "Assistant Executive Engineer (SWD)", 7, 2),
    Category.OTHER: Route("Grievance Cell", "Ward Grievance Officer", 10, 3),
}
FALLBACK = SEED[Category.OTHER]


async def seed_rules(db: AsyncSession, city_id: str = DEFAULT_CITY) -> None:
    """Insert the city-wide rules if missing; never overwrite rules edited in the database."""
    rows = [
        {
            "city_id": city_id,
            "category": category.value,
            "ward_id": None,
            "department": r.department,
            "officer_title": r.officer_title,
            "deadline_days": r.deadline_days,
            "deadline_days_if_injury": r.deadline_days_if_injury,
        }
        for category, r in SEED.items()
    ]
    existing = set(
        (
            await db.execute(
                select(RoutingRule.category).where(
                    RoutingRule.city_id == city_id, RoutingRule.ward_id.is_(None)
                )
            )
        ).scalars()
    )
    missing = [row for row in rows if row["category"] not in existing]
    if missing:
        await db.execute(insert(RoutingRule).values(missing).on_conflict_do_nothing())


async def route_for(db: AsyncSession, city_id: str, category: str, ward_id: str | None) -> Route:
    rows = (
        await db.execute(
            select(RoutingRule).where(
                RoutingRule.city_id == city_id,
                RoutingRule.category == category,
                (RoutingRule.ward_id == ward_id) | RoutingRule.ward_id.is_(None),
            )
        )
    ).scalars()
    # The ward-specific rule wins over the city-wide one.
    best = sorted(rows, key=lambda r: r.ward_id is None)
    if not best:
        return SEED.get(Category(category), FALLBACK) if category in Category else FALLBACK
    r = best[0]
    return Route(r.department, r.officer_title, r.deadline_days, r.deadline_days_if_injury)
