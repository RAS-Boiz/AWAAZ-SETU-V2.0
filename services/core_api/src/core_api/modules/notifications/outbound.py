"""Placing outbound calls. "vobiz" calls for real; "fake" only records them (tests, local)."""

import logging
from dataclasses import dataclass

import httpx

from core_api.settings import settings

log = logging.getLogger(__name__)


class OutboundError(Exception):
    pass


@dataclass
class PlacedCall:
    to: str
    answer_url: str
    call_id: str


FAKE_CALLS: list[PlacedCall] = []  # what the fake provider "dialled", newest last
transport: httpx.AsyncBaseTransport | None = None  # tests swap in a mock


def _digits(number: str) -> str:
    """Vobiz takes E.164 digits without '+': '+919845012345' / '9845012345' -> '919845012345'."""
    digits = "".join(c for c in number if c.isdigit())
    return f"91{digits}" if len(digits) == 10 else digits


async def place_call(to: str, answer_url: str, hangup_url: str) -> str:
    """Rings `to`; when answered, the provider fetches `answer_url`. Returns the call id."""
    if settings.outbound_provider == "fake":
        call = PlacedCall(to=_digits(to), answer_url=answer_url, call_id=f"fake-{len(FAKE_CALLS)}")
        FAKE_CALLS.append(call)
        log.info("fake outbound call to •••%s", call.to[-4:])
        return call.call_id
    if settings.outbound_provider != "vobiz":
        raise OutboundError(f"unknown OUTBOUND_PROVIDER {settings.outbound_provider!r}")
    if not (settings.vobiz_auth_id and settings.vobiz_auth_token and settings.vobiz_from_number):
        raise OutboundError("VOBIZ_AUTH_ID, VOBIZ_AUTH_TOKEN and VOBIZ_FROM_NUMBER are needed")
    body = {
        "from": _digits(settings.vobiz_from_number),
        "to": _digits(to),
        "answer_url": answer_url,
        "answer_method": "POST",
        "hangup_url": hangup_url,
        "hangup_method": "POST",
        "time_limit": 300,
    }
    url = f"{settings.vobiz_api_base}/Account/{settings.vobiz_auth_id}/Call/"
    headers = {"X-Auth-ID": settings.vobiz_auth_id, "X-Auth-Token": settings.vobiz_auth_token}
    try:
        async with httpx.AsyncClient(timeout=15, transport=transport) as c:
            r = await c.post(url, json=body, headers=headers)
    except httpx.HTTPError as exc:
        raise OutboundError(f"Vobiz unreachable: {exc}") from exc
    if r.status_code >= 300:
        raise OutboundError(f"Vobiz refused the call: HTTP {r.status_code} {r.text[:200]}")
    return str(r.json().get("request_uuid", ""))
