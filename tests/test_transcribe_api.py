"""/api/transcribe: validation and the happy path (speech engine stubbed)."""
import os

os.environ.pop("REDIS_URL", None)

import pytest
from fastapi.testclient import TestClient

from backend import main
from backend.llm import LLMError

U = "c" * 32
AUDIO = b"RIFF" + b"\0" * 4000  # size only; the engine is stubbed


@pytest.fixture()
def client(monkeypatch):
    calls = []

    async def fake_transcribe(audio, mime, language, hint, cfg):
        calls.append((mime, language, "T01" in hint))
        return {"text": "  How does smart cutter   compensation work? ", "engine": "stub"}

    monkeypatch.setattr(main.llm, "transcribe", fake_transcribe)
    with TestClient(main.app) as c:
        c.calls = calls
        yield c


def post(c, data=AUDIO, mime="audio/webm", lang="auto", user=U):
    headers = {"X-User-Id": user} if user else {}
    return c.post("/api/transcribe", headers=headers, data={"language": lang},
                  files={"audio": ("speech", data, mime)})


def test_ok(client):
    r = post(client, lang="ta")
    assert r.status_code == 200
    assert r.json()["text"] == "How does smart cutter compensation work?"
    assert client.calls == [("audio/webm", "ta", True)]   # language passed, domain hint included


def test_auto_language_sends_none(client):
    post(client, lang="auto")
    assert client.calls[-1][1] is None


def test_validation(client):
    assert post(client, user=None).status_code == 401
    assert post(client, mime="application/pdf").json()["error_code"] == "VOICE-001"
    assert post(client, lang="fr").json()["error_code"] == "VOICE-001"
    assert post(client, data=b"x" * 10).json()["error_code"] == "VOICE-003"
    big = b"x" * (main.MAX_AUDIO_BYTES + 1)
    assert post(client, data=big).status_code == 413


def test_engine_failure_is_friendly(client, monkeypatch):
    async def boom(*a, **k):
        raise LLMError("rate", "Groq HTTP 429")
    monkeypatch.setattr(main.llm, "transcribe", boom)
    r = post(client)
    assert r.status_code == 502 and r.json()["error_code"] == "VOICE-500"
    assert "429" not in r.json()["message"]               # no provider details leak to the user
