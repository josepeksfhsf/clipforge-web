from fastapi import FastAPI
from fastapi.testclient import TestClient

import ai_video


def test_ai_video_status_is_private_and_never_cached(monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "test-token")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "a-test-owner-key-long-enough")
    calls = []
    monkeypatch.setattr(
        ai_video,
        "_replicate",
        lambda url, payload=None: calls.append((url, payload)) or {"status": "succeeded"},
    )
    app = FastAPI()
    ai_video.install_ai_video(app)

    response = TestClient(app).get(
        "/api/ai-video/abcdefghij1234",
        headers={"x-clipforge-owner-key": "a-test-owner-key-long-enough"},
    )

    assert response.status_code == 200
    assert response.json() == {"status": "done"}
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["pragma"] == "no-cache"
    assert len(calls) == 1
    assert calls[0][0].endswith("/abcdefghij1234")


def test_ai_video_status_rejects_wrong_owner_before_provider_call(monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "test-token")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "a-test-owner-key-long-enough")
    calls = []
    monkeypatch.setattr(
        ai_video, "_replicate", lambda *args, **kwargs: calls.append(args) or {"status": "succeeded"}
    )
    app = FastAPI()
    ai_video.install_ai_video(app)

    response = TestClient(app).get(
        "/api/ai-video/abcdefghij1234",
        headers={"x-clipforge-owner-key": "wrong-owner-key"},
    )

    assert response.status_code == 403
    assert calls == []
