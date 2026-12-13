"""/understand: golden-set accuracy, emergencies, LLM fallbacks, disagreement.

CI has no Sarvam key, so the golden set measures the fallback path (embeddings + keywords).
With the LLM on (staging) accuracy can only go up: it must agree with another method.
"""

import asyncio
import json
import time
from pathlib import Path

import httpx
import pytest

from awaaz_contracts.models import Category
from core_api.modules.understanding import llm
from core_api.modules.understanding.keywords import category_hits
from core_api.modules.understanding.service import pick_category
from core_api.settings import settings
from core_api.text import tokens

pytestmark = pytest.mark.usefixtures("staff")

GOLDEN = [
    json.loads(line)
    for line in (Path(__file__).parent / "golden" / "understand_hi.jsonl")
    .read_text("utf-8")
    .splitlines()
    if line.strip()
]


async def _understand(client, text: str, collected: dict | None = None) -> dict:
    r = await client.post("/understand", json={"text": text, "collected": collected or {}})
    assert r.status_code == 200, r.text
    return r.json()


async def test_golden_set_accuracy(client):
    results = []
    for case in GOLDEN:
        r = await _understand(client, case["text"])
        if r["confidence"] < 0.6:
            r["category"] = None  # the agent would ask again rather than use it
        results.append((case, r))
    category_ok = [r["category"] == c["category"] for c, r in results if not c["emergency"]]
    emergencies = [r["emergency"] for c, r in results if c["emergency"]]
    false_alarms = [r["emergency"] for c, r in results if not c["emergency"]]
    injury_cases = [(c, r) for c, r in results if c["injury"] is not None]
    landmark_cases = [(c, r) for c, r in results if c["landmark"]]

    category_acc = sum(category_ok) / len(category_ok)
    injury_acc = sum(r["injury"] == c["injury"] for c, r in injury_cases) / len(injury_cases)
    landmark_acc = sum(r["landmark_text"] is not None for _, r in landmark_cases) / len(
        landmark_cases
    )
    print(
        f"\ngolden set ({len(GOLDEN)}): category {category_acc:.0%}, "
        f"emergency {sum(emergencies)}/{len(emergencies)}, false alarms {sum(false_alarms)}, "
        f"injury {injury_acc:.0%}, landmark found {landmark_acc:.0%}"
    )
    for case, r in results:
        if not case["emergency"] and r["category"] != case["category"]:
            print(f"  miss: {case['text'][:60]!r} expected {case['category']} got {r['category']}")

    assert category_acc >= 0.80
    assert all(emergencies)  # 100% of emergencies
    assert not any(false_alarms)
    assert injury_acc >= 0.75
    assert landmark_acc >= 0.75


async def test_missing_fields(client):
    r = await _understand(client, "सड़क पर बहुत बड़ा गड्ढा है")
    assert r["category"] == "pothole"
    assert r["missing_fields"] == ["location", "injury"]
    r = await _understand(client, "MG Road ke paas gaddha hai, koi chot nahi lagi")
    assert r["missing_fields"] == []
    # Already collected in this call: not asked again.
    r = await _understand(client, "gaddha hai", {"location": "mg road", "injury": False})
    assert r["missing_fields"] == []
    # Street lights don't need the injury question.
    r = await _understand(client, "Cubbon Park ke paas street light band hai")
    assert r["missing_fields"] == []


def test_disagreement_returns_category_as_missing():
    from core_api.modules.understanding.classifier import Prediction

    water = Prediction(Category.WATER, 0.7, 0.2)
    assert pick_category(Category.POTHOLE, water, Category.GARBAGE)[0] is None
    assert pick_category(Category.POTHOLE, water, Category.POTHOLE)[:2] == (
        Category.POTHOLE,
        "llm+keywords",
    )
    assert pick_category(Category.WATER, water, None)[:2] == (Category.WATER, "llm+embed")
    assert pick_category(None, water, Category.WATER)[:2] == (Category.WATER, "embed+keywords")
    assert pick_category(None, water, Category.POTHOLE)[0] is None  # embeddings strongly disagree
    assert pick_category(None, None, None)[0] is None


@pytest.fixture
def sarvam(monkeypatch):
    """Turn the LLM on with a scripted Sarvam response."""
    monkeypatch.setattr(settings, "sarvam_api_key", "test-key")
    state: dict = {}

    def set_handler(handler):
        monkeypatch.setattr(llm, "transport", httpx.MockTransport(handler))

    state["set"] = set_handler
    return state


def _reply(content: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


async def test_llm_agreeing_with_embeddings(client, sarvam):
    content = json.dumps(
        {
            "category": "pothole",
            "injury": None,
            "emergency": False,
            "landmark_text": "MG Road bus stop",
            "summary_en": "Large pothole near the MG Road bus stop.",
        }
    )
    sarvam["set"](lambda req: _reply(content))
    r = await _understand(client, "MG Road bus stop ke paas sadak par bahut bada gaddha hai")
    assert r["category"] == "pothole" and r["method"] in ("llm+embed", "llm+keywords")
    assert r["summary_en"] == "Large pothole near the MG Road bus stop."
    assert r["landmark_text"] == "MG Road bus stop"


@pytest.mark.parametrize(
    ("text", "llm_injury", "expected"),
    [
        ("सोनी वर्ल्ड सिग्नल के पास सड़क में बहुत बड़ा गड्ढा है", False, None),  # unsaid: ask
        ("Silk Board ke paas gaddha hai, ek bike wala gir gaya", True, True),
        ("Sony World ke paas gaddha hai, kisi ko chot nahi lagi", True, False),  # words win
    ],
)
async def test_llm_saying_no_injury_does_not_skip_the_question(
    client, sarvam, text, llm_injury, expected
):
    content = json.dumps(
        {
            "category": "pothole",
            "injury": llm_injury,
            "emergency": False,
            "landmark_text": None,
            "summary_en": "Pothole.",
        }
    )
    sarvam["set"](lambda req: _reply(content))
    r = await _understand(client, text)
    assert r["injury"] is expected
    assert ("injury" in r["missing_fields"]) is (expected is None)


@pytest.mark.parametrize("failure", ["malformed", "slow", "error"])
async def test_llm_failure_falls_back_fast(client, sarvam, failure):
    async def handler(req: httpx.Request) -> httpx.Response:
        if failure == "slow":
            await asyncio.sleep(5)
        if failure == "error":
            return httpx.Response(500)
        return _reply("{not json")

    sarvam["set"](handler)
    start = time.monotonic()
    r = await _understand(client, "KR Market ke paas kachre ka dher laga hai")
    assert time.monotonic() - start < 1.5  # 0.8 s LLM budget + local work
    assert r["category"] == "garbage" and not r["method"].startswith("llm")


async def test_phone_number_never_sent_to_llm(client, sarvam):
    seen: list[bytes] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req.content)
        return _reply(
            '{"category": null, "injury": null, "emergency": false, '
            '"landmark_text": null, "summary_en": ""}'
        )

    sarvam["set"](handler)
    await _understand(client, "gaddha hai", {"caller_phone": "+919876543210"})
    assert seen and b"9876543210" not in seen[0]


async def test_urgent_injury_keeps_the_problem_and_specific_layout(client):
    result = await _understand(
        client,
        "There is a pothole near Green Glen Layout, Bellandur; five people injured, blood gushing.",
    )

    assert result["emergency"] is True
    assert result["injury"] is True
    assert result["category"] == "pothole"
    assert result["landmark_text"] == "Green Glen Layout"


@pytest.mark.parametrize(
    "text",
    [
        "Water has accumulated due to rain in the area where I am staying.",
        "There is heavy water flooding and water stagnation in the area.",
        "There is water flooding in my area and water is stagnated.",
        "Because water has accumulated here, three people have been injured.",
        "बारिश का पानी सड़क पर भर गया है",
    ],
)
def test_standing_rainwater_is_a_drain_problem_not_water_supply(text):
    # Staging, 2026-12-12: the LLM said drain, keywords said water supply, so the caller was
    # asked "what is the problem?" again and again.
    assert category_hits(tokens(text)).keys() == {Category.DRAIN}


def test_water_supply_is_still_water():
    assert category_hits(tokens("paani nahi aa raha hai")).keys() == {Category.WATER}


@pytest.mark.parametrize(
    "said",
    [
        "There's a portal near my area in Electronic City.",
        "I saw a porthole near Kaadu Peesina Halli.",
        "Potol.",
        "अह Marathahalli में एक portal है",
    ],
)
def test_how_phone_speech_to_text_mishears_pothole(said):
    """Real calls: speech-to-text wrote "portal" or "porthole" for "pothole"."""
    hits = category_hits(tokens(said))
    assert max(hits, key=lambda c: hits[c]) == Category.POTHOLE and hits[Category.POTHOLE] > 0
