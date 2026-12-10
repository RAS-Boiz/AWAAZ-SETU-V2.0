"""Grouping, priority, needs-review, pin correction, ticket detail and recordings."""

import asyncio
import itertools

import pytest

from core_api.settings import settings

_keys = itertools.count()


async def _landmark_id(client, name: str) -> int:
    rows = (await client.get("/landmarks")).json()
    return next(x["id"] for x in rows if x["name"] == name)


async def _complain(client, **fields) -> dict:
    body = {"session_id": f"s{next(_keys)}", "caller_phone": "+919876543210"} | fields
    r = await client.post("/complaints", json=body, headers={"Idempotency-Key": body["session_id"]})
    assert r.status_code == 200, r.text
    return r.json()


async def test_three_calls_about_one_pothole_make_one_ticket(client, count):
    sony = await _landmark_id(client, "Sony World Signal")
    wordings = [
        "Sony World signal ke paas sadak par bahut bada gaddha hai",
        "सोनी वर्ल्ड सिग्नल के सामने सड़क में गड्ढा है",
        "there is a big pothole at the Sony World junction",
    ]
    results = [
        await _complain(client, transcript=t, category="pothole", landmark_id=sony)
        for t in wordings
    ]
    assert len({r["ticket_id"] for r in results}) == 1
    assert [r["is_duplicate"] for r in results] == [False, True, True]
    assert results[-1]["reporter_count"] == 3
    assert results[0]["department"] == "Roads" and results[0]["deadline_at"]
    assert await count("ticket_reporters") == 3
    assert await count("outbox", "type = 'ReporterJoined'") == 2


async def test_same_category_400m_apart_makes_two_tickets(client):
    a = await _complain(client, transcript="gaddha hai yahan", category="pothole",
                        lat=12.9367, lng=77.6267)  # fmt: skip
    b = await _complain(client, transcript="gaddha hai yahan", category="pothole",
                        lat=12.9403, lng=77.6267)  # ~400 m north  # fmt: skip
    assert a["ticket_id"] != b["ticket_id"]


async def test_water_groups_within_300m(client):
    a = await _complain(client, transcript="paani nahi aa raha", category="water",
                        lat=12.9367, lng=77.6267)  # fmt: skip
    b = await _complain(client, transcript="nal mein paani nahi aa raha", category="water",
                        lat=12.9387, lng=77.6267)  # ~220 m  # fmt: skip
    assert a["ticket_id"] == b["ticket_id"]


async def test_different_category_same_place_makes_two_tickets(client):
    sony = await _landmark_id(client, "Sony World Signal")
    a = await _complain(client, transcript="bada gaddha hai", category="pothole", landmark_id=sony)
    b = await _complain(client, transcript="kachra pada hai", category="garbage", landmark_id=sony)
    assert a["ticket_id"] != b["ticket_id"]


async def test_twenty_identical_complaints_at_once_make_one_ticket(client, count):
    forum = await _landmark_id(client, "Forum Mall Koramangala")
    results = await asyncio.gather(
        *[
            _complain(
                client,
                transcript="Forum mall ke paas kachra pada hai",
                category="garbage",
                landmark_id=forum,
            )  # fmt: skip
            for _ in range(20)
        ]
    )
    assert len({r["ticket_id"] for r in results}) == 1
    assert max(r["reporter_count"] for r in results) == 20
    assert await count("tickets") == 1
    assert await count("ticket_reporters") == 20


async def test_priority_thresholds_and_events(client, count):
    lm = await _landmark_id(client, "Cubbon Park")
    text = "Cubbon Park ke paas street light band hai"
    priorities = [
        (await _complain(client, transcript=text, category="streetlight", landmark_id=lm))[
            "priority"
        ]
        for _ in range(10)
    ]
    assert priorities[8] == "normal" and priorities[9] == "high"  # 10 reporters
    assert await count("outbox", "type = 'TicketPriorityChanged'") == 1


async def test_injury_raises_priority_and_shortens_deadline(client):
    lm = await _landmark_id(client, "Agara Lake")
    first = await _complain(client, transcript="Agara lake ke paas gaddha", category="pothole",
                            landmark_id=lm)  # fmt: skip
    hurt = await _complain(client, transcript="Agara lake ke gaddhe mein gir gaya, chot lagi",
                           category="pothole", landmark_id=lm, injury=True)  # fmt: skip
    assert hurt["ticket_id"] == first["ticket_id"]
    assert first["priority"] == "normal" and hurt["priority"] == "high"
    assert hurt["deadline_at"] < first["deadline_at"]


async def test_emergency_is_critical(client):
    r = await _complain(client, transcript="taar gira hai", category="other", emergency=True)
    assert r["priority"] == "critical"


async def test_no_landmark_needs_review_and_never_groups(client):
    a = await _complain(client, transcript="hamare ghar ke saamne gaddha", category="pothole")
    b = await _complain(client, transcript="hamare ghar ke saamne gaddha", category="pothole")
    assert a["ticket_id"] != b["ticket_id"]
    review = (await client.get("/tickets", params={"needs_review": True})).json()
    assert {t["id"] for t in review} == {a["ticket_id"], b["ticket_id"]}


async def test_area_is_too_coarse_to_group(client):
    area = await _landmark_id(client, "Koramangala")
    a = await _complain(client, transcript="Koramangala mein gaddha", category="pothole",
                        landmark_id=area)  # fmt: skip
    b = await _complain(client, transcript="Koramangala mein gaddha", category="pothole",
                        landmark_id=area)  # fmt: skip
    assert a["ticket_id"] != b["ticket_id"]


@pytest.fixture
async def clean_aliases(sessionmaker):
    """Learned aliases persist in the landmarks table; remove this test's before and after."""
    from sqlalchemy import text

    from core_api.modules.geo.service import index

    async def clean() -> None:
        async with sessionmaker() as db, db.begin():
            await db.execute(
                text(
                    "UPDATE landmarks SET aliases = ARRAY(SELECT a FROM unnest(aliases) a "
                    "WHERE a NOT LIKE 'purana %')"
                )
            )
        index.invalidate()

    await clean()
    yield
    await clean()


async def test_pin_correction_learns_the_alias(client, clean_aliases):
    phrase = "purana hanuman mandir wali gali"
    r = await _complain(
        client, transcript=f"{phrase} ke paas gaddha", category="pothole", landmark_text=phrase
    )
    assert (await client.post("/geo/resolve", json={"landmark_text": phrase})).json()[
        "matches"
    ] == []
    lm = await _landmark_id(client, "Bull Temple")
    p = await client.patch(f"/tickets/{r['ticket_id']}/location", json={"landmark_id": lm})
    assert p.status_code == 200, p.text
    assert p.json()["needs_review"] is False and p.json()["landmark_name"] == "Bull Temple"
    [match] = (await client.post("/geo/resolve", json={"landmark_text": phrase})).json()["matches"]
    assert match["name"] == "Bull Temple"  # the next caller's words now resolve


async def test_pin_drop_and_validation(client):
    r = await _complain(client, transcript="gaddha", category="pothole")
    bad = await client.patch(f"/tickets/{r['ticket_id']}/location", json={"lat": 12.9})
    assert bad.status_code == 422
    ok = await client.patch(
        f"/tickets/{r['ticket_id']}/location", json={"lat": 12.95, "lng": 77.60}
    )
    assert (ok.json()["lat"], ok.json()["lng"]) == (12.95, 77.60)


async def test_ticket_detail_masks_callers(client):
    lm = await _landmark_id(client, "Town Hall")
    r = await _complain(client, transcript="Town hall ke paas kachra", category="garbage",
                        landmark_id=lm, summary_en="Garbage near Town Hall")  # fmt: skip
    d = (await client.get(f"/tickets/{r['ticket_id']}")).json()
    assert (
        d["department"] == "Solid Waste Management" and d["summary_en"] == "Garbage near Town Hall"
    )
    [reporter] = d["reporters"]
    assert reporter["caller"] == "•••• 3210" and "9876" not in reporter["caller"]
    assert (await client.get("/tickets/00000000-0000-0000-0000-000000000000")).status_code == 404


async def test_sort_by_priority(client):
    await _complain(client, transcript="a", category="garbage")
    await _complain(client, transcript="b", category="pothole", injury=True)
    first = (await client.get("/tickets", params={"sort": "priority"})).json()[0]
    assert first["priority"] == "high"


@pytest.fixture
def recordings(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "recordings_dir", str(tmp_path))
    monkeypatch.setattr(settings, "internal_api_token", "secret")
    monkeypatch.setattr(settings, "public_api_base", "http://test")
    return tmp_path


async def test_recording_upload_and_signed_link(client, recordings):
    r = await _complain(client, transcript="gaddha", category="pothole")
    session_id = f"s{next(_keys) - 1}"  # the session _complain just used
    complaint_id = (await client.get(f"/tickets/{r['ticket_id']}")).json()["reporters"][0][
        "complaint_id"
    ]
    wav = b"RIFF" + b"\x00" * 100
    assert (await client.put(f"/recordings/{session_id}", content=wav)).status_code == 401
    up = await client.put(
        f"/recordings/{session_id}", content=wav, headers={"Authorization": "Bearer secret"}
    )
    assert up.status_code == 204
    detail = (await client.get(f"/tickets/{r['ticket_id']}")).json()
    assert detail["reporters"][0]["has_recording"] is True
    link = (await client.get(f"/recordings/{complaint_id}/url")).json()
    path = link["url"].removeprefix("http://test")
    audio = await client.get(path)
    assert audio.status_code == 200 and audio.content == wav
    assert (await client.get(path.replace("sig=", "sig=0"))).status_code == 403
