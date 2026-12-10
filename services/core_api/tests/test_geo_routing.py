"""Geo (/geo/resolve, landmark learning) and routing (department + deadline)."""

from datetime import UTC, datetime, timedelta

import pytest

from awaaz_contracts.models import Category
from core_api.modules.routing.rules import SEED, route_for

pytestmark = pytest.mark.usefixtures("staff")

# 30 phrases callers might say: misspellings, both scripts, whole sentences.
PHRASES = [
    ("MG Road bus stop ke paas", "MG Road Metro Station"),
    ("एमजी रोड के पास", "MG Road Metro Station"),
    ("silk bord junction", "Silk Board Junction"),
    ("सिल्क बोर्ड", "Silk Board Junction"),
    ("sony world signal ke saamne", "Sony World Signal"),
    ("सोनी वर्ल्ड सिग्नल", "Sony World Signal"),
    ("forum mall koramangala", "Forum Mall Koramangala"),
    ("majestic bus stand", "Majestic Bus Station"),
    ("मैजेस्टिक", "Majestic Bus Station"),
    ("kempegowda bus station", "Majestic Bus Station"),
    ("k r market", "KR Market"),
    ("के आर मार्केट के पास", "KR Market"),
    ("cubban park", "Cubbon Park"),
    ("लालबाग", "Lalbagh Main Gate"),
    ("lal bagh gate", "Lalbagh Main Gate"),
    ("bull temple road", "Bull Temple"),
    ("jayanagar 4th block complex", "Jayanagar 4th Block Complex"),
    ("banashankari mandir", "Banashankari Temple"),
    ("st john hospital", "St John's Hospital"),
    ("agara lake ke paas", "Agara Lake"),
    ("marathahalli bridge ke neeche", "Marathahalli Bridge"),
    ("मराठाहल्ली ब्रिज", "Marathahalli Bridge"),
    ("phoenix mall whitefield", "Phoenix Marketcity"),
    ("hebbal flyover", "Hebbal Flyover"),
    ("yeshwantpur station", "Yeshwanthpur Railway Station"),
    ("orion mall", "Orion Mall"),
    ("iskcon temple", "ISKCON Temple"),
    ("domlur flyover ke upar", "Domlur Flyover"),
    ("trinity circle metro", "Trinity Circle"),
    ("commercial street", "Commercial Street"),
]


async def _resolve(client, phrase: str) -> list[dict]:
    r = await client.post("/geo/resolve", json={"landmark_text": phrase})
    assert r.status_code == 200, r.text
    return r.json()["matches"]


async def test_landmark_phrases_resolve(client):
    correct = []
    for phrase, expected in PHRASES:
        matches = await _resolve(client, phrase)
        ok = len(matches) == 1 and matches[0]["name"] == expected
        if not ok:
            print(f"  geo miss: {phrase!a} -> {[m['name'] for m in matches]}")
        correct.append(ok)
    rate = sum(correct) / len(correct)
    print(f"\ngeo: {sum(correct)}/{len(correct)} phrases resolved ({rate:.0%})")
    assert rate >= 0.9


async def test_ambiguous_phrase_returns_choices(client):
    names = {m["name"] for m in await _resolve(client, "railway station ke paas")}
    assert {"KSR City Railway Station", "Yeshwanthpur Railway Station"} <= names
    assert len(names) >= 2


async def test_unknown_phrase_returns_nothing(client):
    assert await _resolve(client, "hamare ghar ke saamne") == []
    assert await _resolve(client, "") == []


async def test_area_is_coarse_and_loses_to_landmark(client):
    [area] = await _resolve(client, "koramangala mein")
    assert area["kind"] == "area"
    [lm] = await _resolve(client, "forum mall koramangala")
    assert lm["kind"] == "landmark"


async def test_landmarks_list(client):
    r = await client.get("/landmarks")
    assert r.status_code == 200
    rows = r.json()
    assert len([x for x in rows if x["kind"] == "landmark"]) >= 30
    assert all(x["ward_id"] for x in rows)


@pytest.mark.parametrize("category", list(Category))
@pytest.mark.parametrize("ward", ["koramangala", "jayanagar", "not-a-ward", None])
async def test_every_category_and_ward_routes(sessionmaker, category, ward):
    async with sessionmaker() as db:
        route = await route_for(db, "bengaluru", category.value, ward)
    assert route.department and route.officer_title
    start = datetime(2026, 12, 1, tzinfo=UTC)
    normal, injured = route.deadline(start, False), route.deadline(start, True)
    assert normal > start and injured < normal  # injury shortens the deadline


async def test_ward_specific_rule_wins(sessionmaker):
    from sqlalchemy import text

    async with sessionmaker() as db, db.begin():
        await db.execute(
            text(
                "INSERT INTO routing_rules (city_id, category, ward_id, department, "
                "officer_title, deadline_days, deadline_days_if_injury) VALUES "
                "('bengaluru', 'pothole', 'test-ward', 'Roads (Test Ward)', 'AE', 4, 1) "
                "ON CONFLICT DO NOTHING"
            )
        )
    async with sessionmaker() as db:
        special = await route_for(db, "bengaluru", "pothole", "test-ward")
        general = await route_for(db, "bengaluru", "pothole", "koramangala")
    assert special.department == "Roads (Test Ward)"
    assert general.department == SEED[Category.POTHOLE].department
    assert special.deadline(datetime(2026, 1, 1, tzinfo=UTC), False) - datetime(
        2026, 1, 1, tzinfo=UTC
    ) == timedelta(days=4)


async def test_index_loads_on_a_freshly_booted_machine(client, monkeypatch):
    """Regression: monotonic() starts near 0 after boot (CI runners, a restarted server)."""
    from core_api.modules.geo import service

    service.index.invalidate()
    monkeypatch.setattr(service.time, "monotonic", lambda: 12.0)  # booted 12 s ago
    assert len((await client.get("/landmarks")).json()) >= 30
