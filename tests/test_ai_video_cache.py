"""Cache-control regression tests for owner-only AI video endpoints."""
from fastapi.testclient import TestClient
import ai_video
import main


def test_ai_video_responses_are_private_and_never_cached(monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "test-token")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "test-owner-key-long-enough")
    monkeypatch.setattr(ai_video, "_replicate", lambda *args, **kwargs: {"status": "processing"})
    monkeypatch.setattr(ai_video, "_CALLS", [])

    client = TestClient(main.app)
    unauthorized = client.get("/api/ai-video/abcdefghij1234")
    assert unauthorized.status_code == 403
    assert unauthorized.headers["cache-control"] == "private, no-store"
    assert unauthorized.headers["pragma"] == "no-cache"

    authorized = client.get(
        "/api/ai-video/abcdefghij1234",
        headers={"x-clipforge-owner-key": "test-owner-key-long-enough"},
    )
    assert authorized.status_code == 200
    assert authorized.json() == {"status": "working"}
    assert authorized.headers["cache-control"] == "private, no-store"
    assert authorized.headers["pragma"] == "no-cache"

    missing = client.get(
        "/api/ai-video/not-a-valid-id",
        headers={"x-clipforge-owner-key": "test-owner-key-long-enough"},
    )
    assert missing.status_code == 404
    assert missing.headers["cache-control"] == "private, no-store"
    assert missing.headers["pragma"] == "no-cache"


def test_ai_video_framework_validation_errors_are_private(monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "test-token")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "test-owner-key-long-enough")
    calls = []
    monkeypatch.setattr(ai_video, "_replicate", lambda *args, **kwargs: calls.append(args))
    client = TestClient(main.app)

    response = client.post(
        "/api/ai-video",
        headers={"x-clipforge-owner-key": "test-owner-key-long-enough"},
    )

    assert response.status_code == 422
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["pragma"] == "no-cache"
    assert calls == []

 
def test_ai_video_daily_limit_rejects_before_provider_call(monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "test-token")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", "test-owner-key-long-enough")
    monkeypatch.setenv("CLIPFORGE_AI_VIDEO_DAILY_LIMIT", "0")
    calls = []
    monkeypatch.setattr(ai_video, "_replicate", lambda *args, **kwargs: calls.append(args))
    monkeypatch.setattr(ai_video, "_CALLS", [])

    client = TestClient(main.app)
    response = client.post(
        "/api/ai-video",
        headers={"x-clipforge-owner-key": "test-owner-key-long-enough"},
        json={"prompt": "A cinematic vertical city scene"},
    )

    assert response.status_code == 429
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["pragma"] == "no-cache"
    assert calls == []

def test_ai_video_fails_closed_when_provider_or_owner_config_is_missing(monkeypatch):
    monkeypatch.delenv("REPLICATE_API_TOKEN", raising=False)
    monkeypatch.delenv("CLIPFORGE_OWNER_KEY", raising=False)
    calls = []
    monkeypatch.setattr(ai_video, "_replicate", lambda *args, **kwargs: calls.append(args))
    client = TestClient(main.app)

    response = client.get("/api/ai-video/abcdefghij1234")

    assert response.status_code == 503
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["pragma"] == "no-cache"
    assert calls == []



def test_ai_video_download_does_not_forward_replicate_api_token(monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "secret-test-token")
    captured = {}

    class FakeReply:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, limit):
            return bytes([0, 0, 0, 24]) + b"ftypisom00000000"

    class FakeOpener:
        def open(self, request, timeout):
            captured["url"] = request.full_url
            captured["authorization"] = request.get_header("Authorization")
            captured["timeout"] = timeout
            return FakeReply()

    monkeypatch.setattr(ai_video, "_OPENER", FakeOpener())

    result = ai_video._download("https://replicate.delivery/example/video.mp4")

    assert result[4:8] == b"ftyp"
    assert captured["authorization"] is None
    assert captured["url"].startswith("https://replicate.delivery/")
