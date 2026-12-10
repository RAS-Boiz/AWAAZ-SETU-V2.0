"""Who may call what: the sprint endpoints are closed to anonymous callers."""

import pytest

SERVICE = {"Authorization": "Bearer test-service-token"}
TICKET = "00000000-0000-0000-0000-000000000000"


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/tickets", None),
        ("GET", f"/tickets/{TICKET}", None),
        ("PATCH", f"/tickets/{TICKET}/location", {"lat": 12.9, "lng": 77.6}),
        ("GET", "/landmarks", None),
        ("GET", f"/recordings/{TICKET}/url", None),
        ("POST", "/understand", {"text": "gaddha hai"}),
        ("POST", "/geo/resolve", {"landmark_text": "sony world"}),
    ],
)
async def test_anonymous_is_refused(client, method, path, body):
    r = await client.request(method, path, json=body)
    assert r.status_code == 401, (path, r.text)


@pytest.mark.parametrize("path", ["/tickets", "/landmarks", f"/recordings/{TICKET}/url"])
async def test_service_token_is_not_an_officer(client, path):
    """The voice agent's token files complaints; it doesn't open the officer dashboard."""
    assert (await client.get(path, headers=SERVICE)).status_code == 401


async def test_voice_agent_may_understand_and_resolve(client):
    r = await client.post("/understand", json={"text": "gaddha hai"}, headers=SERVICE)
    assert r.status_code == 200, r.text
    r = await client.post("/geo/resolve", json={"landmark_text": "sony world"}, headers=SERVICE)
    assert r.status_code == 200, r.text


async def test_bad_bearer_is_refused_even_with_an_officer_cookie(client, officer):
    r = await client.post("/understand", json={"text": "x"}, headers={"Authorization": "Bearer no"})
    assert r.status_code == 401
