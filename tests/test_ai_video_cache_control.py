"""Regression coverage for private caching on owner-only AI video responses.

Provider calls are stubbed; these tests never contact Replicate or spend API credits.
"""
from fastapi import FastAPI
from fastapi.testclient import TestClient

import ai_video


OWNER_KEY = "owner-key-0123456789-abcdef012345"


def _client(monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "test-token-not-used")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", OWNER_KEY)
    app = FastAPI()
    ai_video.install_ai_video(app)
    return TestClient(app)


def test_ai_video_creation_response_is_private_and_not_cached(monkeypatch):
    monkeypatch.setattr(ai_video, "_take_slot", lambda: None)
    monkeypatch.setattr(ai_video, "_replicate", lambda *_args: {"id": "abcdefghij"})
    response = _client(monkeypatch).post(
        "/api/ai-video",
        json={"prompt": "A cinematic landscape at sunset"},
        headers={"x-clipforge-owner-key": OWNER_KEY},
    )

    assert response.status_code == 202
    assert response.json() == {"id": "abcdefghij"}
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_ai_video_status_response_is_private_and_not_cached(monkeypatch):
    monkeypatch.setattr(ai_video, "_prediction", lambda _pid: {"status": "succeeded"})
    response = _client(monkeypatch).get(
        "/api/ai-video/abcdefghij",
        headers={"x-clipforge-owner-key": OWNER_KEY},
    )

    assert response.status_code == 200
    assert response.json() == {"status": "done"}
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_ai_video_file_response_is_private_and_not_cached(monkeypatch):
    mp4 = b"0000ftypisom" + b"test-video"
    monkeypatch.setattr(
        ai_video,
        "_prediction",
        lambda _pid: {"status": "succeeded", "output": "https://replicate.delivery/video.mp4"},
    )
    monkeypatch.setattr(ai_video, "_download", lambda _url: mp4)
    response = _client(monkeypatch).get(
        "/api/ai-video/abcdefghij/file",
        headers={"x-clipforge-owner-key": OWNER_KEY},
    )

    assert response.status_code == 200
    assert response.content == mp4
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_ai_video_download_slot_is_released_after_provider_error(monkeypatch):
    import threading

    import pytest
    from fastapi import HTTPException

    class FailingOpener:
        def open(self, _request, timeout):
            raise OSError("simulated CDN failure")

    slot = threading.BoundedSemaphore(1)
    monkeypatch.setattr(ai_video, "_DOWNLOAD_SLOT", slot)
    monkeypatch.setattr(ai_video, "_OPENER", FailingOpener())

    with pytest.raises(HTTPException) as exc:
        ai_video._download("https://replicate.delivery/video.mp4")

    assert exc.value.status_code == 502
    # A failed CDN request must not permanently consume the only download slot.
    assert slot.acquire(blocking=False)
    slot.release()


def test_ai_video_creation_rejects_wrong_owner_before_quota_or_provider(monkeypatch):
    calls = {"quota": 0, "provider": 0}

    def unexpected_quota():
        calls["quota"] += 1
        raise AssertionError("unauthorized request must not consume quota")

    def unexpected_provider(*_args):
        calls["provider"] += 1
        raise AssertionError("unauthorized request must not call Replicate")

    monkeypatch.setattr(ai_video, "_take_slot", unexpected_quota)
    monkeypatch.setattr(ai_video, "_replicate", unexpected_provider)

    response = _client(monkeypatch).post(
        "/api/ai-video",
        json={"prompt": "A cinematic landscape at sunset"},
        headers={"x-clipforge-owner-key": "wrong-owner-key"},
    )

    assert response.status_code == 403
    assert calls == {"quota": 0, "provider": 0}


def test_ai_video_status_and_file_reject_wrong_owner_before_provider(monkeypatch):
    calls = {"prediction": 0, "download": 0}

    def unexpected_prediction(_pid):
        calls["prediction"] += 1
        raise AssertionError("unauthorized request must not query Replicate")

    def unexpected_download(_url):
        calls["download"] += 1
        raise AssertionError("unauthorized request must not download media")

    monkeypatch.setattr(ai_video, "_prediction", unexpected_prediction)
    monkeypatch.setattr(ai_video, "_download", unexpected_download)
    client = _client(monkeypatch)
    headers = {"x-clipforge-owner-key": "wrong-owner-key"}

    status = client.get("/api/ai-video/abcdefghij", headers=headers)
    file_response = client.get("/api/ai-video/abcdefghij/file", headers=headers)

    assert status.status_code == 403
    assert status.headers["cache-control"] == "private, no-store"
    assert status.headers["x-content-type-options"] == "nosniff"
    assert file_response.status_code == 403
    assert file_response.headers["cache-control"] == "private, no-store"
    assert file_response.headers["x-content-type-options"] == "nosniff"
    assert calls == {"prediction": 0, "download": 0}


def test_ai_video_rejects_owner_key_shorter_than_32_utf8_bytes(monkeypatch):
    calls = {"quota": 0, "provider": 0}

    def unexpected_quota():
        calls["quota"] += 1
        raise AssertionError("invalid owner configuration must not consume quota")

    def unexpected_provider(*_args):
        calls["provider"] += 1
        raise AssertionError("invalid owner configuration must not call Replicate")

    monkeypatch.setattr(ai_video, "_take_slot", unexpected_quota)
    monkeypatch.setattr(ai_video, "_replicate", unexpected_provider)
    client = _client(monkeypatch)
    short_key = "x" * 31
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", short_key)

    response = client.post(
        "/api/ai-video",
        json={"prompt": "A cinematic landscape at sunset"},
        headers={"x-clipforge-owner-key": short_key},
    )

    assert response.status_code == 503
    assert calls == {"quota": 0, "provider": 0}


def test_ai_video_rejects_missing_owner_key_before_quota_or_provider(monkeypatch):
    calls = {"quota": 0, "provider": 0}

    def unexpected_quota():
        calls["quota"] += 1
        raise AssertionError("missing owner configuration must not consume quota")

    def unexpected_provider(*_args):
        calls["provider"] += 1
        raise AssertionError("missing owner configuration must not call Replicate")

    monkeypatch.setattr(ai_video, "_take_slot", unexpected_quota)
    monkeypatch.setattr(ai_video, "_replicate", unexpected_provider)
    client = _client(monkeypatch)
    monkeypatch.delenv("CLIPFORGE_OWNER_KEY")

    response = client.post(
        "/api/ai-video",
        json={"prompt": "A cinematic landscape at sunset"},
        headers={"x-clipforge-owner-key": OWNER_KEY},
    )

    assert response.status_code == 503
    assert calls == {"quota": 0, "provider": 0}


def test_ai_video_cdn_download_never_receives_replicate_bearer_token(monkeypatch):
    import io

    captured = {}
    mp4 = b"0000ftypisomtest-video"

    class CapturingOpener:
        def open(self, request, timeout):
            captured["request"] = request
            captured["timeout"] = timeout
            return io.BytesIO(mp4)

    monkeypatch.setenv("REPLICATE_API_TOKEN", "secret-test-token-must-not-leak")
    monkeypatch.setattr(ai_video, "_OPENER", CapturingOpener())

    assert ai_video._download("https://replicate.delivery/video.mp4") == mp4

    request = captured["request"]
    assert captured["timeout"] == 60
    assert request.headers.get("Authorization") is None
    assert request.unredirected_hdrs.get("Authorization") is None



def test_ai_video_download_rejects_untrusted_cdn_urls_without_network(monkeypatch):
    import pytest
    from fastapi import HTTPException

    class NeverOpen:
        def open(self, *_args, **_kwargs):
            raise AssertionError("untrusted CDN URL must be rejected before network access")

    monkeypatch.setattr(ai_video, "_OPENER", NeverOpen())
    unsafe_urls = (
        "http://replicate.delivery/video.mp4",
        "https://replicate.delivery.evil.example/video.mp4",
        "https://evil.example/replicate.delivery/video.mp4",
        "https://replicate.delivery@evil.example/video.mp4",
        "https://replicate.delivery:443/video.mp4",
        "https://localhost/video.mp4",
    )

    for url in unsafe_urls:
        with pytest.raises(HTTPException) as exc:
            ai_video._download(url)
        assert exc.value.status_code == 502


def test_ai_video_cdn_opener_refuses_redirects():
    # A trusted CDN response must not be able to redirect the server to an
    # untrusted host; the opener's redirect handler must stop it locally.
    handler = ai_video._NoRedirect()

    assert handler.redirect_request(
        None,
        None,
        302,
        "Found",
        {},
        "https://evil.example/collect",
    ) is None

def test_ai_video_unknown_prediction_id_is_rejected_before_provider(monkeypatch):
    import pytest
    from fastapi import HTTPException

    calls = []

    def unexpected_provider(url, payload=None):
        calls.append((url, payload))
        raise AssertionError("unknown prediction IDs must not reach Replicate")

    monkeypatch.setattr(ai_video, "_PREDICTIONS", {})
    monkeypatch.setattr(ai_video, "_replicate", unexpected_provider)

    with pytest.raises(HTTPException) as unknown:
        ai_video._prediction("abcdefghij1234")
    assert unknown.value.status_code == 404

    with pytest.raises(HTTPException) as malformed:
        ai_video._prediction("../not-an-id")
    assert malformed.value.status_code == 404

    assert calls == []

def test_ai_video_expired_prediction_is_removed_before_provider(monkeypatch):
    import time

    import pytest
    from fastapi import HTTPException

    expired_id = "expiredprediction1"
    monkeypatch.setattr(
        ai_video,
        "_PREDICTIONS",
        {expired_id: time.time() - ai_video._PREDICTION_TTL_SECONDS - 1},
    )
    calls = []

    def unexpected_provider(url, payload=None):
        calls.append((url, payload))
        raise AssertionError("expired prediction IDs must not reach Replicate")

    monkeypatch.setattr(ai_video, "_replicate", unexpected_provider)

    with pytest.raises(HTTPException) as exc:
        ai_video._prediction(expired_id)

    assert exc.value.status_code == 404
    assert expired_id not in ai_video._PREDICTIONS
    assert calls == []

def test_ai_video_fresh_prediction_is_allowed_and_expired_siblings_are_pruned(monkeypatch):
    import time

    fresh_id = "freshprediction123"
    expired_id = "expiredprediction456"
    now = time.time()
    monkeypatch.setattr(
        ai_video,
        "_PREDICTIONS",
        {
            fresh_id: now,
            expired_id: now - ai_video._PREDICTION_TTL_SECONDS - 1,
        },
    )
    calls = []
    monkeypatch.setattr(
        ai_video,
        "_replicate",
        lambda url, payload=None: calls.append((url, payload)) or {"status": "processing"},
    )

    result = ai_video._prediction(fresh_id)

    assert result == {"status": "processing"}
    assert calls == [(ai_video.STATUS_URL + fresh_id, None)]
    assert fresh_id in ai_video._PREDICTIONS
    assert expired_id not in ai_video._PREDICTIONS

def test_ai_video_replicate_rejects_untrusted_api_urls_before_network(monkeypatch):
    import pytest
    from fastapi import HTTPException

    class NeverOpen:
        def open(self, *_args, **_kwargs):
            raise AssertionError("untrusted API URL must be rejected before sending credentials")

    monkeypatch.setenv("REPLICATE_API_TOKEN", "secret-test-token-must-not-leak")
    monkeypatch.setattr(ai_video, "_OPENER", NeverOpen())
    unsafe_urls = (
        "http://api.replicate.com/v1/predictions",
        "https://api.replicate.com.evil.example/v1/predictions",
        "https://api.replicate.com@evil.example/v1/predictions",
        "https://api.replicate.com:443/v1/predictions",
        "https://api.replicate.com/v1/predictions?next=evil",
        "https://api.replicate.com/v1/predictions#fragment",
    )

    for url in unsafe_urls:
        with pytest.raises(HTTPException) as exc:
            ai_video._replicate(url)
        assert exc.value.status_code == 502


def test_ai_video_replicate_sends_bearer_only_to_exact_api_origin(monkeypatch):
    import io

    captured = {}
    token = "replicate-test-token-never-sent-to-network"

    class CapturingOpener:
        def open(self, request, timeout):
            captured["request"] = request
            captured["timeout"] = timeout
            return io.BytesIO(b'{"id":"prediction123","status":"starting"}')

    monkeypatch.setenv("REPLICATE_API_TOKEN", token)
    monkeypatch.setattr(ai_video, "_OPENER", CapturingOpener())

    result = ai_video._replicate(ai_video.STATUS_URL + "prediction123")

    assert result == {"id": "prediction123", "status": "starting"}
    request = captured["request"]
    assert request.full_url == ai_video.STATUS_URL + "prediction123"
    assert captured["timeout"] == 30
    assert request.unredirected_hdrs.get("Authorization") == "Bearer " + token
    assert request.headers.get("Authorization") is None
    assert token not in request.full_url


def test_ai_video_status_unknown_prediction_is_404_without_provider_lookup(monkeypatch):
    calls = []

    def unexpected_provider(url, payload=None):
        calls.append((url, payload))
        raise AssertionError("unknown prediction IDs must not reach Replicate")

    monkeypatch.setattr(ai_video, "_PREDICTIONS", {})
    monkeypatch.setattr(ai_video, "_replicate", unexpected_provider)
    response = _client(monkeypatch).get(
        "/api/ai-video/abcdefghij",
        headers={"x-clipforge-owner-key": OWNER_KEY},
    )

    assert response.status_code == 404
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert calls == []


def test_ai_video_file_unknown_prediction_is_404_without_provider_or_download(monkeypatch):
    calls = []

    def unexpected_provider(url, payload=None):
        calls.append(("provider", url, payload))
        raise AssertionError("unknown prediction IDs must not reach Replicate")

    def unexpected_download(url):
        calls.append(("download", url))
        raise AssertionError("unknown prediction IDs must not start a download")

    monkeypatch.setattr(ai_video, "_PREDICTIONS", {})
    monkeypatch.setattr(ai_video, "_replicate", unexpected_provider)
    monkeypatch.setattr(ai_video, "_download", unexpected_download)
    response = _client(monkeypatch).get(
        "/api/ai-video/abcdefghij/file",
        headers={"x-clipforge-owner-key": OWNER_KEY},
    )

    assert response.status_code == 404
    assert calls == []



def test_ai_video_file_expired_prediction_is_404_without_provider_or_download(monkeypatch):
    import time

    expired_id = "expiredfileprediction1"
    monkeypatch.setattr(
        ai_video,
        "_PREDICTIONS",
        {expired_id: time.time() - ai_video._PREDICTION_TTL_SECONDS - 1},
    )
    calls = []

    def unexpected_provider(url, payload=None):
        calls.append(("provider", url, payload))
        raise AssertionError("expired prediction IDs must not reach Replicate")

    def unexpected_download(url):
        calls.append(("download", url))
        raise AssertionError("expired prediction IDs must not start a download")

    monkeypatch.setattr(ai_video, "_replicate", unexpected_provider)
    monkeypatch.setattr(ai_video, "_download", unexpected_download)
    response = _client(monkeypatch).get(
        f"/api/ai-video/{expired_id}/file",
        headers={"x-clipforge-owner-key": OWNER_KEY},
    )

    assert response.status_code == 404
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert expired_id not in ai_video._PREDICTIONS
    assert calls == []
