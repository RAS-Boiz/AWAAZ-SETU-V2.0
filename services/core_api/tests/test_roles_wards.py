"""Stage 1c: officer roles, the wards they cover, and how a ticket gets its ward."""

from typing import Any

import pytest
from sqlalchemy import text

from core_api.modules.wards import assign_landmark_wards

PASSWORD = "correct horse battery"


async def _wards(sessionmaker: Any, lat: float, lng: float) -> None:
    """East 1 is a 2 km square around (lat, lng); East 2 is the square to its east."""
    async with sessionmaker.begin() as db:
        await db.execute(
            text("""
                INSERT INTO bengaluru_wards
                    (corporation, number, name, name_kn, boundary_version, source_url, boundary)
                VALUES
                  ('East', 1, 'Ward one', 'ಒಂದು', 'test', 'fixture',
                   ST_Multi(ST_MakeEnvelope(:lng - 0.01, :lat - 0.01, :lng + 0.01, :lat + 0.01,
                                            4326))),
                  ('East', 2, 'Ward two', 'ಎರಡು', 'test', 'fixture',
                   ST_Multi(ST_MakeEnvelope(:lng + 0.01, :lat - 0.01, :lng + 0.03, :lat + 0.01,
                                            4326)))
            """),
            {"lat": lat, "lng": lng},
        )


async def _landmark(sessionmaker: Any) -> tuple[int, float, float]:
    async with sessionmaker.begin() as db:
        row = (
            await db.execute(
                text(
                    "SELECT id, ST_Y(geometry(location)), ST_X(geometry(location)) "
                    "FROM landmarks WHERE kind = 'landmark' ORDER BY id LIMIT 1"
                )
            )
        ).one()
    return int(row[0]), float(row[1]), float(row[2])


async def _file(client: Any, key: str, **body: Any) -> str:
    r = await client.post(
        "/complaints",
        json={"session_id": key, "caller_phone": "test", "category": "pothole"} | body,
        headers={"Idempotency-Key": key},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["ticket_id"])


async def _sign_in(client: Any, create_officer: Any, email: str, role: str, **kw: Any) -> None:
    await create_officer(email, PASSWORD, role=role, **kw)
    r = await client.post("/auth/officer/login", json={"email": email, "password": PASSWORD})
    assert r.status_code == 200, r.text


@pytest.fixture
async def setup(staff: Any, sessionmaker: Any) -> dict[str, Any]:
    """Two wards around a known landmark, and tickets: one at the landmark (East 1, by the
    landmark), one pinned in East 2, one with no place at all."""
    landmark_id, lat, lng = await _landmark(sessionmaker)
    await _wards(sessionmaker, lat, lng)
    return {
        "landmark": await _file(staff, "at-landmark", landmark_id=landmark_id),
        "east2": await _file(
            staff, "pinned", lat=lat, lng=lng + 0.02, location_source="map_pin", category="water"
        ),
        "nowhere": await _file(staff, "nowhere", place_text="somewhere", category="garbage"),
        "lat": lat,
        "lng": lng,
    }


async def test_landmark_decides_the_ward_and_pins_stay_automatic(staff, setup):
    tickets = {t["id"]: t for t in (await staff.get("/tickets")).json()}
    at_landmark = tickets[setup["landmark"]]
    assert (at_landmark["ward"]["corporation"], at_landmark["ward"]["number"]) == ("East", 1)
    assert at_landmark["ward_source"] == "landmark"
    assert tickets[setup["east2"]]["ward"]["number"] == 2
    assert tickets[setup["east2"]]["ward_source"] == "auto"
    assert tickets[setup["nowhere"]]["ward"] is None
    assert tickets[setup["nowhere"]]["ward_source"] is None


async def test_ward_officer_sees_only_their_wards(client, staff, setup, create_officer):
    await _sign_in(client, create_officer, "east1@example.in", "ward_officer", wards=(("East", 1),))
    me = (await client.get("/auth/officer/me")).json()
    assert me["role"] == "ward_officer"
    assert [(w["corporation"], w["number"], w["name"]) for w in me["wards"]] == [
        ("East", 1, "Ward one")
    ]

    assert [t["id"] for t in (await client.get("/tickets")).json()] == [setup["landmark"]]
    assert (await client.get(f"/tickets/{setup['landmark']}")).status_code == 200
    for other in (setup["east2"], setup["nowhere"]):
        assert (await client.get(f"/tickets/{other}")).status_code == 404
        assert (await client.get(f"/tickets/{other}/events")).status_code == 404
        r = await client.patch(
            f"/tickets/{other}/status",
            json={"status": "acknowledged", "note_code": "crew_assigned"},
        )
        assert r.status_code == 404
    ok = await client.patch(
        f"/tickets/{setup['landmark']}/status",
        json={"status": "acknowledged", "note_code": "crew_assigned"},
    )
    assert ok.status_code == 200, ok.text

    # Ward officers neither move tickets between wards nor work the callbacks queue.
    r = await client.patch(
        f"/tickets/{setup['nowhere']}/ward", json={"corporation": "East", "number": 1}
    )
    assert r.status_code == 403
    assert (await client.get("/callbacks")).status_code == 403
    assert (await client.get("/officers")).status_code == 403


async def test_supervisor_assigns_a_ward_and_the_ward_officer_then_sees_it(
    client, staff, setup, create_officer
):
    nowhere = setup["nowhere"]
    bad = await staff.patch(f"/tickets/{nowhere}/ward", json={"corporation": "East", "number": 9})
    assert bad.status_code == 422
    r = await staff.patch(f"/tickets/{nowhere}/ward", json={"corporation": "East", "number": 2})
    assert r.status_code == 200, r.text
    assert (r.json()["ward"]["number"], r.json()["ward_source"]) == (2, "officer")
    assert r.json()["ward_status"] == "identified"

    events = (await staff.get(f"/tickets/{nowhere}/events")).json()
    assert events[-1]["kind"] == "ward_set"
    assert events[-1]["data"]["to"] == {"corporation": "East", "number": 2, "name": "Ward two"}

    await _sign_in(client, create_officer, "east2@example.in", "ward_officer", wards=(("East", 2),))
    assert {t["id"] for t in (await client.get("/tickets")).json()} == {setup["east2"], nowhere}


async def test_officer_pin_moves_the_ticket_to_that_ward(staff, setup):
    r = await staff.patch(
        f"/tickets/{setup['nowhere']}/location", json={"lat": setup["lat"], "lng": setup["lng"]}
    )
    assert r.status_code == 200, r.text
    assert (r.json()["ward"]["number"], r.json()["ward_source"]) == (1, "officer")
    filtered = (
        await staff.get("/tickets", params={"corporation": "East", "ward_number": 1})
    ).json()
    assert {t["id"] for t in filtered} == {setup["landmark"], setup["nowhere"]}


async def test_callback_agent_sees_only_callbacks(client, staff, setup, create_officer):
    await _sign_in(client, create_officer, "agent@example.in", "callback_agent")
    assert (await client.get("/callbacks")).status_code == 200
    assert (await client.get("/tickets")).status_code == 403
    assert (await client.get(f"/tickets/{setup['landmark']}")).status_code == 403


async def test_admin_manages_roles_and_wards(client, staff, setup, create_officer):
    await create_officer("someone@example.in", PASSWORD, role="ward_officer")
    await _sign_in(client, create_officer, "admin@example.in", "admin")
    officers = {o["email"]: o for o in (await client.get("/officers")).json()}
    someone = officers["someone@example.in"]
    assert someone["role"] == "ward_officer" and someone["wards"] == []

    r = await client.patch(
        f"/officers/{someone['id']}",
        json={
            "wards": [{"corporation": "East", "number": 2}, {"corporation": "East", "number": 1}]
        },
    )
    assert r.status_code == 200, r.text
    assert [w["number"] for w in r.json()["wards"]] == [1, 2]
    unknown = await client.patch(
        f"/officers/{someone['id']}", json={"wards": [{"corporation": "West", "number": 5}]}
    )
    assert unknown.status_code == 422 and "West 5" in unknown.json()["detail"]
    r = await client.patch(f"/officers/{someone['id']}", json={"role": "supervisor"})
    assert r.json()["role"] == "supervisor"

    me = officers["admin@example.in"]
    assert (
        await client.patch(f"/officers/{me['id']}", json={"role": "supervisor"})
    ).status_code == 409


async def test_existing_landmark_tickets_get_their_ward_after_an_import(staff, sessionmaker):
    landmark_id, lat, lng = await _landmark(sessionmaker)
    ticket = await _file(staff, "before-import", landmark_id=landmark_id)
    assert (await staff.get(f"/tickets/{ticket}")).json()["ward"] is None

    await _wards(sessionmaker, lat, lng)
    async with sessionmaker.begin() as db:
        assert await assign_landmark_wards(db) == 1
        assert await assign_landmark_wards(db) == 0  # already assigned: nothing to do
    detail = (await staff.get(f"/tickets/{ticket}")).json()
    assert (detail["ward"]["number"], detail["ward_source"]) == (1, "landmark")


async def test_a_landmark_near_a_ward_edge_still_decides_the_ward(staff, sessionmaker):
    """Junctions sit on the roads that divide wards: about 30 m inside still counts."""
    landmark_id, lat, lng = await _landmark(sessionmaker)
    async with sessionmaker.begin() as db:
        await db.execute(
            text("""
                INSERT INTO bengaluru_wards
                    (corporation, number, name, name_kn, boundary_version, source_url, boundary)
                VALUES
                  ('South', 28, 'Edge ward', 'ಅಂಚು', 'test', 'fixture',
                   ST_Multi(ST_MakeEnvelope(:lng - 0.01, :lat - 0.01, :lng + 0.0003, :lat + 0.01,
                                            4326))),
                  ('South', 29, 'Next ward', 'ಮುಂದಿನ', 'test', 'fixture',
                   ST_Multi(ST_MakeEnvelope(:lng + 0.0003, :lat - 0.01, :lng + 0.02, :lat + 0.01,
                                            4326)))
            """),
            {"lat": lat, "lng": lng},
        )
    ticket = await _file(staff, "junction", landmark_id=landmark_id)
    detail = (await staff.get(f"/tickets/{ticket}")).json()
    assert (detail["ward"]["number"], detail["ward_source"]) == (28, "landmark")
