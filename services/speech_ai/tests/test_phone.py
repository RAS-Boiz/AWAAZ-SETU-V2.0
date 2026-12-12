"""/phone/reply and /phone/is-place: the phone agent's AI wording (Sarvam is mocked)."""

import json

import httpx
import pytest
from fastapi.testclient import TestClient
from speech_ai import app as speech


@pytest.fixture
def sarvam(monkeypatch):
    calls: list[dict] = []
    replies: list[httpx.Response] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        return replies.pop(0)

    monkeypatch.setattr(speech, "sarvam_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(speech.settings, "sarvam_api_key", "key")
    monkeypatch.setattr(speech.settings, "speech_team_token", "")
    return calls, replies


def chat(content: dict) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(content)}}]})


def test_reply_is_worded_in_the_call_language(sarvam):
    calls, replies = sarvam
    replies.append(chat({"reply": " ಸರಿ,  ಗುಂಡಿ ಎಲ್ಲಿದೆ? "}))
    r = TestClient(speech.app).post(
        "/phone/reply",
        json={
            "language": "kn-IN",
            "purpose": "ask_location",
            "question": "ಈ ಸಮಸ್ಯೆ ಎಲ್ಲಿದೆ?",
            "caller_said": "There is a big pothole",
            "known": {"problem": "pothole", "injured": None},
        },
    )
    assert r.status_code == 200 and r.json() == {"reply": "ಸರಿ, ಗುಂಡಿ ಎಲ್ಲಿದೆ?"}
    system, user = calls[0]["messages"]
    assert "Kannada" in system["content"] and "where exactly" in system["content"]
    assert "Never say the complaint is registered" in system["content"]
    assert json.loads(user["content"])["caller_said"] == "There is a big pothole"


@pytest.mark.parametrize(
    "response",
    [httpx.Response(402, json={"error": "credits"}), chat({"wrong": 1})],
)
def test_reply_failure_is_a_502_so_the_script_is_said(sarvam, response):
    _, replies = sarvam
    replies.append(response)
    r = TestClient(speech.app).post("/phone/reply", json={"purpose": "confirm"})
    assert r.status_code == 502


def test_unknown_purpose_is_refused(sarvam):
    r = TestClient(speech.app).post("/phone/reply", json={"purpose": "file_it"})
    assert r.status_code == 422


@pytest.mark.parametrize("answer", [True, False])
def test_is_place(sarvam, answer):
    calls, replies = sarvam
    replies.append(chat({"is_place": answer}))
    r = TestClient(speech.app).post("/phone/is-place", json={"text": "mera naam Ravi hai"})
    assert r.status_code == 200 and r.json() == {"is_place": answer}
    assert calls[0]["messages"][1]["content"] == "mera naam Ravi hai"


def test_without_a_key_it_says_so(monkeypatch):
    monkeypatch.setattr(speech.settings, "sarvam_api_key", "")
    monkeypatch.setattr(speech.settings, "speech_team_token", "")
    r = TestClient(speech.app).post("/phone/is-place", json={"text": "x"})
    assert r.status_code == 503


def test_a_re_ask_names_only_what_is_missing_and_english_stays_english(sarvam):
    calls, replies = sarvam
    replies.append(chat({"reply": "What kind of problem is it?"}))
    r = TestClient(speech.app).post(
        "/phone/reply",
        json={"language": "en-IN", "purpose": "not_understood", "need": "issue"},
    )
    assert r.status_code == 200
    system, user = calls[0]["messages"]
    assert "never Hindi or Hinglish" in system["content"]
    assert "Do NOT ask where it is" in json.loads(user["content"])["need"]
