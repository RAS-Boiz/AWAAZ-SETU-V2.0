import json

import pytest
from sqlalchemy import text

from core_api.ward_import import CORPORATION_COUNTS, install_wards, parse_wards
from core_api.ward_suggestions import WARD_CATALOG, suggest_wards

pytestmark = pytest.mark.usefixtures("staff")


async def test_coordinates_resolve_only_when_inside_one_ward(client, sessionmaker):
    async with sessionmaker.begin() as db:
        await db.execute(
            text("""
            INSERT INTO bengaluru_wards
                (corporation, number, name, name_kn, boundary_version, source_url, boundary)
            VALUES
                ('East', 1, 'Test ward one', 'ಪರೀಕ್ಷೆ', 'test', 'fixture',
                 ST_Multi(ST_MakeEnvelope(77.60, 12.95, 77.62, 12.97, 4326))),
                ('East', 2, 'Test ward two', 'ಪರೀಕ್ಷೆ', 'test', 'fixture',
                 ST_Multi(ST_MakeEnvelope(77.62, 12.95, 77.64, 12.97, 4326)))
        """)
        )

    cases = [
        ("pin", {"lat": 12.96, "lng": 77.61, "location_source": "map_pin"}, 1, "pothole"),
        ("gps", {"lat": 12.96, "lng": 77.63, "accuracy_m": 10}, 2, "water"),
        ("edge", {"lat": 12.96, "lng": 77.62, "location_source": "map_pin"}, None, "garbage"),
        ("uncertain", {"lat": 12.96, "lng": 77.6202, "accuracy_m": 45}, None, "streetlight"),
        ("old-gps", {"lat": 12.96, "lng": 77.61}, None, "drain"),
        ("spoken", {"place_text": "Bellandur"}, None, "other"),
    ]
    ids = {}
    expected = {}
    for key, location, ward, category in cases:
        response = await client.post(
            "/complaints",
            json={"session_id": key, "caller_phone": "test", "category": category} | location,
            headers={"Idempotency-Key": key},
        )
        assert response.status_code == 200, response.text
        ticket_id = response.json()["ticket_id"]
        ids[key] = ticket_id
        expected[ticket_id] = ward

    # The background geocoder can add a neighbourhood center inside a ward.
    async with sessionmaker.begin() as db:
        await db.execute(
            text("""
                UPDATE complaints
                SET location_source = 'geocoded',
                    location = ST_GeogFromText('SRID=4326;POINT(77.61 12.96)')
                WHERE session_id = 'spoken'
            """)
        )

    response = await client.get("/tickets")
    assert response.status_code == 200, response.text
    for ticket in response.json():
        ward = ticket["ward"]
        assert (ward["number"] if ward else None) == expected[ticket["id"]]
        assert ticket["ward_status"] == ("identified" if ward else "verification_needed")
        if ward:
            assert ward["corporation"] == "East"
            assert ward["boundary_version"] == "test"
            assert ticket["suggested_wards"] == []
        if ticket["id"] == ids["spoken"]:
            assert [(w["corporation"], w["number"]) for w in ticket["suggested_wards"]] == [
                ("East", 47)
            ]

    filtered = await client.get("/tickets", params={"corporation": "East", "ward_number": 1})
    assert [ticket["id"] for ticket in filtered.json()] == [ids["pin"]]

    boundaries = (await client.get("/wards")).json()
    assert boundaries["type"] == "FeatureCollection"
    assert [ward["properties"]["number"] for ward in boundaries["features"]] == [1, 2]


async def test_import_validates_geometry_before_replacing_ward_set(client, sessionmaker):
    polygon = {
        "type": "Polygon",
        "coordinates": [[[77.6, 12.9], [77.61, 12.9], [77.61, 12.91], [77.6, 12.9]]],
    }
    features = [
        {
            "properties": {
                "Corporation": corporation,
                "ward_id": number,
                "ward_name": f"Test ward {number}",
                "ward_name_kn": "ಪರೀಕ್ಷೆ",
            },
            "geometry": polygon,
        }
        for corporation, count in CORPORATION_COUNTS.items()
        for number in range(1, count + 1)
    ]
    with pytest.raises(ValueError, match="Incomplete"):
        parse_wards({"type": "FeatureCollection", "features": features[:-1]})

    wards = parse_wards({"type": "FeatureCollection", "features": features})
    await install_wards(wards, "verified-test", "fixture", session_factory=sessionmaker)
    wards[0]["geometry"] = json.dumps(
        {
            "type": "Polygon",
            "coordinates": [[[77.6, 12.9], [77.61, 12.9], [77.6, 12.9], [77.6, 12.9]]],
        }
    )
    with pytest.raises(ValueError, match="Central 1"):
        await install_wards(wards, "invalid-test", "fixture", session_factory=sessionmaker)

    response = await client.get("/wards")
    imported = response.json()["features"]
    assert len(imported) == 369
    assert {ward["properties"]["boundary_version"] for ward in imported} == {"verified-test"}


async def test_pilot_import_selects_wards_and_preserves_other_boundaries(client, sessionmaker):
    features = [
        {
            "properties": {
                "Corporation": "East",
                "ward_id": number,
                "ward_name": f"Test ward {number}",
                "ward_name_kn": "ಪರೀಕ್ಷೆ",
            },
            "geometry": {
                "type": "Polygon",
                "coordinates": [
                    [[lng, 12.9], [lng + 0.005, 12.9], [lng + 0.005, 12.91], [lng, 12.9]]
                ],
            },
        }
        for number, lng in [(46, 77.61), (47, 77.62)]
    ]
    document = {"type": "FeatureCollection", "features": features}
    ward_46 = parse_wards(document, pilot_wards={("East", 46)})
    ward_47 = parse_wards(document, pilot_wards={("East", 47)})
    with pytest.raises(ValueError, match="Incomplete"):
        parse_wards(document, pilot_wards={("East", 48)})

    await install_wards(ward_46, "pilot-test", "fixture", pilot=True, session_factory=sessionmaker)
    with pytest.raises(ValueError, match="same boundary version"):
        await install_wards(
            ward_47, "other-version", "fixture", pilot=True, session_factory=sessionmaker
        )
    await install_wards(ward_47, "pilot-test", "fixture", pilot=True, session_factory=sessionmaker)
    response = await client.get("/wards")
    assert [ward["properties"]["number"] for ward in response.json()["features"]] == [46, 47]


def test_spoken_ward_names_and_aliases_remain_suggestions():
    assert len({(ward.corporation, ward.number) for ward in WARD_CATALOG}) == 369

    def ids(place: str) -> list[tuple[str, int]]:
        return [(ward.corporation, ward.number) for ward in suggest_wards(place)]

    assert ids("Near Belandur bus stop, Bangalore") == [("East", 47)]
    assert ids("Indiranagar Stop Bengaluru.") == [("Central", 15)]
    assert ids("பெல்லந்தூர், பெங்களூர்") == [("East", 47)]
    assert ids("Bellandur or Marathahalli") == [("East", 45), ("East", 47)]
    assert ids("Bengaluru") == []
