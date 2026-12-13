"""Map search during calls (Ola Maps): /geo/resolve with `precise`, and filing the spot."""

import json
from typing import Any

import httpx
import pytest

from core_api.modules.geo import ola
from core_api.settings import settings

NAGARJUNA = {
    "description": "Nagarjuna, Outer Ring Road, Marathahalli, Bengaluru, Karnataka",
    "structured_formatting": {"main_text": "Nagarjuna", "secondary_text": "Marathahalli"},
    "geometry": {"location": {"lat": 12.9563, "lng": 77.7011}},
    "types": ["restaurant", "food", "point_of_interest", "establishment"],
}
MARATHAHALLI_AREA = {
    "description": "Marathahalli, Bengaluru, Karnataka",
    "structured_formatting": {"main_text": "Marathahalli"},
    "geometry": {"location": {"lat": 12.9591, "lng": 77.6974}},
    "types": ["sublocality", "political"],
}


@pytest.fixture
def maps(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """A fake Ola Maps: answers with `state["results"]`, records each request."""
    state: dict[str, Any] = {"results": [NAGARJUNA], "requests": [], "status": 200}

    def handler(request: httpx.Request) -> httpx.Response:
        state["requests"].append(request)
        return httpx.Response(state["status"], json={"predictions": state["results"]})

    monkeypatch.setattr(ola, "transport", httpx.MockTransport(handler))
    monkeypatch.setattr(settings, "ola_maps_api_key", "test-ola-key")
    ola._cache.clear()
    return state


SERVICE = {"Authorization": "Bearer test-service-token"}


async def _resolve(client: Any, **body: Any) -> dict[str, Any]:
    r = await client.post("/geo/resolve", json=body, headers=SERVICE)
    assert r.status_code == 200, r.text
    return dict(r.json())


async def test_precise_resolve_finds_a_spot_near_the_area(client, maps):
    found = await _resolve(
        client,
        landmark_text="Nagarjuna restaurant",
        precise=True,
        near_lat=12.9591,
        near_lng=77.6974,
        near_name="Marathahalli",
    )
    assert found["point"]["name"] == "Nagarjuna"
    assert found["point"]["accuracy_m"] == 100
    (request,) = maps["requests"]
    assert request.url.path == "/places/v1/autocomplete"
    assert request.url.params["input"] == "Nagarjuna restaurant, Marathahalli, Bengaluru"
    assert request.url.params["location"] == "12.9591,77.6974"
    assert request.url.params["api_key"] == "test-ola-key"


async def test_no_map_search_unless_asked_or_when_a_landmark_matches(client, maps):
    assert (await _resolve(client, landmark_text="Nagarjuna restaurant"))["point"] is None
    found = await _resolve(client, landmark_text="sony world signal", precise=True)
    assert found["matches"][0]["kind"] == "landmark" and found["point"] is None
    assert maps["requests"] == []  # never called


async def test_areas_far_places_and_unnamed_suggestions_are_not_spots(client, maps):
    maps["results"] = [MARATHAHALLI_AREA]  # an area, not a spot
    assert (await _resolve(client, landmark_text="Marathahalli side", precise=True))[
        "point"
    ] is None
    far = dict(NAGARJUNA, geometry={"location": {"lat": 13.10, "lng": 77.59}})  # Yelahanka
    maps["results"] = [far]
    found = await _resolve(
        client, landmark_text="Nagarjuna", precise=True, near_lat=12.9591, near_lng=77.6974
    )
    assert found["point"] is None  # 17 km from the area they named
    maps["results"] = [NAGARJUNA]
    found = await _resolve(client, landmark_text="the blue gate", precise=True)
    assert found["point"] is None  # the caller never said "Nagarjuna"


# Real Ola answers from call AS-1031 ("There is a lot of garbage in Marathahalli").
PG_IN_MARATHAHALLI = {
    "description": "Sri Sai Balaji PG For Gents, Beside Saint Thomas Church, Munnekolala, "
    "Marathalli, Bengaluru, Karnataka",
    "structured_formatting": {
        "main_text": "Sri Sai Balaji PG For Gents, Beside Saint Thomas Church, SGR Dental "
        "College Road, Munnekolala, Marathalli, Bengaluru, Karnataka"
    },
    "geometry": {"location": {"lat": 12.9512, "lng": 77.7105}},
    "types": ["street_address"],
}
SCHOOL_ON_MARATHAHALLI_ROAD = {
    "description": "St.Patricks Academy Bengaluru, 256, Sarjapur - Marathahalli Rd, Bengaluru",
    "structured_formatting": {"main_text": "St.Patricks Academy Bengaluru"},
    "geometry": {"location": {"lat": 12.93, "lng": 77.69}},
    "types": ["street_address"],
}
GODREJ_SCHOOL = {
    "description": "Electronic City (Godrej Nurture), Electronic City Phase 1, Bengaluru",
    "structured_formatting": {"main_text": "Electronic City (Godrej Nurture)"},
    "geometry": {"location": {"lat": 12.85, "lng": 77.66}},
    "types": ["school", "establishment"],
}


async def test_only_an_area_never_becomes_a_spot(client, maps):
    """AS-1031: the caller said only "Marathahalli"; the agent filed a PG there as the spot."""
    maps["results"] = [SCHOOL_ON_MARATHAHALLI_ROAD, PG_IN_MARATHAHALLI]
    for said in ("Marathahalli", "lot of garbage in Marathahalli", "near Marathalli, Bengaluru"):
        found = await _resolve(client, landmark_text=said, precise=True, near_name="Marathahalli")
        assert found["point"] is None, said
    assert maps["requests"] == []  # nothing beyond the area: Ola is not even asked
    point = ola.pick({"predictions": [PG_IN_MARATHAHALLI]}, "Marathahalli PG", None)
    assert point is None  # "PG" alone is a kind of place, not its name


async def test_a_place_counts_only_when_its_own_name_was_said(client, maps):
    maps["results"] = [GODREJ_SCHOOL]
    found = await _resolve(
        client, landmark_text="Electronic City, Godrej", precise=True, near_name="Electronic City"
    )
    assert found["point"] is None  # its name is the area; "Godrej" alone is not enough
    maps["results"] = [SCHOOL_ON_MARATHAHALLI_ROAD, PG_IN_MARATHAHALLI]
    found = await _resolve(
        client, landmark_text="Sri Sai Balaji PG", precise=True, near_name="Marathahalli"
    )
    assert found["point"]["name"] == "Sri Sai Balaji PG For Gents"  # named, without the address
    gate = dict(GODREJ_SCHOOL, structured_formatting={"main_text": "Infosys Gate 10"})
    assert ola.pick({"predictions": [gate]}, "Infosys gate 1", None) is None
    assert ola.pick({"predictions": [gate]}, "Infosys gate 10", None) is not None
    shop = dict(GODREJ_SCHOOL, structured_formatting={"main_text": "Sephora (Forum Mall"})
    assert ola.pick({"predictions": [shop]}, "Forum mall", None) is None  # a shop inside it
    shop = dict(GODREJ_SCHOOL, structured_formatting={"main_text": "CaratLane Forum Mall"})
    assert ola.pick({"predictions": [shop]}, "Forum mall", None) is None


async def test_map_search_failures_leave_the_call_going(client, maps, monkeypatch):
    maps["status"] = 429  # rate limited
    assert (await _resolve(client, landmark_text="Nagarjuna hotel", precise=True))["point"] is None
    monkeypatch.setattr(settings, "ola_maps_api_key", "")  # switched off
    maps["status"] = 200
    assert (await _resolve(client, landmark_text="Nagarjuna mess", precise=True))["point"] is None
    assert len(maps["requests"]) == 1


def test_the_key_is_never_logged(maps, caplog):
    import asyncio

    with caplog.at_level("INFO"):
        point = asyncio.run(ola.find_place("Nagarjuna restaurant"))
    assert point is not None
    assert "test-ola-key" not in caplog.text


async def test_the_voice_agent_files_a_map_search_spot(staff, client):
    r = await staff.post(
        "/complaints",
        json={
            "session_id": "ps1",
            "caller_phone": "+919876543210",
            "category": "water",
            "landmark_text": "Marathahalli; Nagarjuna restaurant [map: Nagarjuna]",
            "lat": 12.9563,
            "lng": 77.7011,
            "accuracy_m": 100,
            "location_source": "place_search",
        },
        headers={"Idempotency-Key": "ps1"},
    )
    assert r.status_code == 200, r.text
    ticket_id = r.json()["ticket_id"]
    ticket = (await staff.get(f"/tickets/{ticket_id}")).json()
    assert ticket["needs_review"] is False  # an exact spot: no officer needed to place it
    assert ticket["location_source"] == "place_search"
    assert (round(ticket["lat"], 4), round(ticket["lng"], 4)) == (12.9563, 77.7011)
    assert ticket["location_accuracy_m"] == 100
    assert "Nagarjuna restaurant" in ticket["reporters"][0]["landmark_text"]


async def test_citizens_cannot_send_map_search_locations(client):
    sent = await client.post(
        "/auth/citizen/otp", json={"phone": "98450 12345", "language": "hi-IN"}
    )
    code = sent.json()["dev_code"]
    token = (
        await client.post("/auth/citizen/verify", json={"phone": "98450 12345", "code": code})
    ).json()["token"]
    r = await client.post(
        "/complaints",
        json={
            "session_id": "web_ps",
            "caller_phone": "x",
            "category": "water",
            "lat": 12.95,
            "lng": 77.70,
            "location_source": "place_search",
        },
        headers={"Idempotency-Key": "web_ps", "Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 422
    assert "voice agent" in json.dumps(r.json())
