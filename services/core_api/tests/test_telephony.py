from urllib.parse import parse_qs, urlparse


async def test_stream_url_creates_session(client, count):
    r = await client.get("/telephony/stream-url", params={"CallSid": "CA1", "CallFrom": "0981"})
    assert r.status_code == 200
    url = urlparse(r.json()["url"])
    q = parse_qs(url.query)
    assert q["mode"] == ["intake"]
    assert q["session"][0].startswith("sess_")
    assert await count("call_sessions", "exotel_call_sid = 'CA1'") == 1


async def test_status_callback_accepts_get_and_post(client):
    assert (await client.get("/telephony/status", params={"CallSid": "CA1"})).status_code == 200
    r = await client.post("/telephony/status", data={"CallSid": "CA1", "Status": "completed"})
    assert r.status_code == 200


async def test_healthz(client):
    assert (await client.get("/healthz")).json() == {"ok": True}
