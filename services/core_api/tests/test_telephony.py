import xml.etree.ElementTree as ET
from urllib.parse import parse_qs, urlparse


async def test_stream_url_creates_session(client, count):
    r = await client.get("/telephony/stream-url", params={"CallSid": "CA1", "CallFrom": "0981"})
    assert r.status_code == 200
    url = urlparse(r.json()["url"])
    q = parse_qs(url.query)
    assert q["mode"] == ["intake"]
    assert q["session"][0].startswith("sess_")
    assert await count("call_sessions", "exotel_call_sid = 'CA1'") == 1


async def test_vobiz_answer_returns_stream_xml(client, count):
    r = await client.post("/telephony/vobiz/answer", data={"CallUUID": "vz-1", "From": "0981"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/xml")
    root = ET.fromstring(r.text)  # must be well-formed: '&' in the URL escaped as '&amp;'
    stream = root.find("Stream")
    assert stream is not None and stream.get("bidirectional") == "true"
    assert stream.get("contentType") == "audio/x-l16;rate=8000"
    q = parse_qs(urlparse((stream.text or "").strip()).query)
    assert q["provider"] == ["vobiz"] and q["mode"] == ["intake"]
    assert q["session"][0].startswith("sess_")
    assert await count("call_sessions", "exotel_call_sid = 'vz-1'") == 1


async def test_status_callback_accepts_get_and_post(client):
    assert (await client.get("/telephony/status", params={"CallSid": "CA1"})).status_code == 200
    r = await client.post("/telephony/status", data={"CallSid": "CA1", "Status": "completed"})
    assert r.status_code == 200


async def test_healthz(client):
    assert (await client.get("/healthz")).json() == {"ok": True}


async def test_vobiz_complaint_gets_caller_from_answer_url(client, count):
    # Vobiz's media stream has no caller number; the complaint takes it from the call session.
    r = await client.post(
        "/telephony/vobiz/answer", data={"CallUUID": "vz-2", "From": "919876543210"}
    )
    stream = ET.fromstring(r.text).find("Stream")
    assert stream is not None
    sid = parse_qs(urlparse((stream.text or "").strip()).query)["session"][0]
    body = {"session_id": sid, "caller_phone": "unknown", "category": "garbage"}
    headers = {"Authorization": "Bearer test-service-token", "Idempotency-Key": f"{sid}-final"}
    r = await client.post("/complaints", json=body, headers=headers)
    assert r.status_code == 200
    assert await count("complaints", f"session_id = '{sid}' AND caller_phone = '919876543210'") == 1


async def test_vobiz_outbound_call_records_the_citizen_not_our_number(client, count):
    # From a real outbound test call: Vobiz sends our number as From and the citizen as To.
    r = await client.post(
        "/telephony/vobiz/answer",
        data={
            "CallUUID": "vz-out",
            "Direction": "outbound",
            "From": "918000000000",
            "To": "919845012345",
        },
    )
    assert r.status_code == 200
    assert await count("call_sessions", "caller_phone = '919845012345'") == 1
