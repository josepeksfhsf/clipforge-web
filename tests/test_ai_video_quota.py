import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

import ai_video
import main


OWNER_KEY = "owner-key-for-regression-test-32-bytes"


def test_failed_prediction_creation_releases_daily_quota(monkeypatch):
    """A provider rejection must not burn the only daily slot."""
    monkeypatch.setenv("REPLICATE_API_TOKEN", "test-token")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", OWNER_KEY)
    monkeypatch.setenv("CLIPFORGE_AI_VIDEO_DAILY_LIMIT", "1")
    monkeypatch.setattr(ai_video, "_CALLS", [])
    monkeypatch.setattr(ai_video, "_PREDICTIONS", {})

    calls = []

    def provider(url, payload=None):
        calls.append((url, payload))
        if len(calls) == 1:
            raise HTTPException(502, "simulated provider failure")
        return {"id": "abcdefghij1234", "status": "starting"}

    monkeypatch.setattr(ai_video, "_replicate", provider)
    headers = {"x-clipforge-owner-key": OWNER_KEY}

    with TestClient(main.app) as client:
        failed = client.post("/api/ai-video", json={"prompt": "a cinematic fox"}, headers=headers)
        assert failed.status_code == 502
        assert ai_video._CALLS == []

        retried = client.post("/api/ai-video", json={"prompt": "a cinematic fox"}, headers=headers)
        assert retried.status_code == 202
        assert retried.json() == {"id": "abcdefghij1234"}
        assert len(calls) == 2
        assert len(ai_video._CALLS) == 1

        limited = client.post("/api/ai-video", json={"prompt": "another scene"}, headers=headers)
        assert limited.status_code == 429
        assert len(calls) == 2


def test_invalid_prediction_response_releases_daily_quota(monkeypatch):
    """A malformed provider response must also release its reservation."""
    monkeypatch.setenv("REPLICATE_API_TOKEN", "test-token")
    monkeypatch.setenv("CLIPFORGE_OWNER_KEY", OWNER_KEY)
    monkeypatch.setenv("CLIPFORGE_AI_VIDEO_DAILY_LIMIT", "1")
    monkeypatch.setattr(ai_video, "_CALLS", [])
    monkeypatch.setattr(ai_video, "_PREDICTIONS", {})

    calls = []

    def provider(url, payload=None):
        calls.append((url, payload))
        if len(calls) == 1:
            return {"id": "../not-a-prediction"}
        return {"id": "abcdefghij1234", "status": "starting"}

    monkeypatch.setattr(ai_video, "_replicate", provider)
    headers = {"x-clipforge-owner-key": OWNER_KEY}

    with TestClient(main.app) as client:
        malformed = client.post("/api/ai-video", json={"prompt": "a cinematic fox"}, headers=headers)
        assert malformed.status_code == 502
        assert ai_video._CALLS == []

        retried = client.post("/api/ai-video", json={"prompt": "a cinematic fox"}, headers=headers)
        assert retried.status_code == 202
        assert retried.json() == {"id": "abcdefghij1234"}
        assert len(calls) == 2
        assert len(ai_video._CALLS) == 1


def test_quota_release_removes_only_its_own_reservation(monkeypatch):
    """Concurrent reservations with identical timestamps must remain distinct."""
    monkeypatch.setenv("CLIPFORGE_AI_VIDEO_DAILY_LIMIT", "2")
    monkeypatch.setattr(ai_video, "_CALLS", [])
    monkeypatch.setattr(ai_video.time, "monotonic", lambda: 1234.0)

    first = ai_video._take_slot()
    second = ai_video._take_slot()

    assert first is not second
    assert len(ai_video._CALLS) == 2

    ai_video._release_slot(first)

    assert len(ai_video._CALLS) == 1
    assert ai_video._CALLS[0][1] is second


def test_expired_quota_reservations_do_not_block_new_generation(monkeypatch):
    """A reservation older than 24 hours must be pruned before enforcing the limit."""
    monkeypatch.setenv("CLIPFORGE_AI_VIDEO_DAILY_LIMIT", "1")
    expired_token = object()
    monkeypatch.setattr(ai_video, "_CALLS", [(100.0, expired_token)])
    monkeypatch.setattr(ai_video.time, "monotonic", lambda: 100.0 + 86400.0 + 0.01)

    reservation = ai_video._take_slot()

    assert reservation is not expired_token
    assert len(ai_video._CALLS) == 1
    assert ai_video._CALLS[0][1] is reservation


def test_expired_prediction_is_rejected_before_provider_request(monkeypatch):
    """Expired prediction IDs must not trigger another provider API request."""
    prediction_id = "abcdefghij1234"
    monkeypatch.setattr(ai_video, "_PREDICTIONS", {prediction_id: 100.0})
    monkeypatch.setattr(
        ai_video.time,
        "time",
        lambda: 100.0 + ai_video._PREDICTION_TTL_SECONDS + 0.01,
    )

    provider_calls = []

    def provider(url, payload=None):
        provider_calls.append((url, payload))
        return {"status": "succeeded"}

    monkeypatch.setattr(ai_video, "_replicate", provider)

    with pytest.raises(HTTPException) as exc:
        ai_video._prediction(prediction_id)

    assert exc.value.status_code == 404
    assert provider_calls == []
    assert prediction_id not in ai_video._PREDICTIONS



def test_prediction_expires_at_exact_ttl_boundary(monkeypatch):
    """A prediction is expired once its age reaches the configured TTL."""
    prediction_id = "abcdefghij1234"
    monkeypatch.setattr(ai_video, "_PREDICTIONS", {prediction_id: 100.0})
    monkeypatch.setattr(
        ai_video.time,
        "time",
        lambda: 100.0 + ai_video._PREDICTION_TTL_SECONDS,
    )
    provider_calls = []
    monkeypatch.setattr(
        ai_video,
        "_replicate",
        lambda url, payload=None: provider_calls.append((url, payload)),
    )

    with pytest.raises(HTTPException) as exc:
        ai_video._prediction(prediction_id)

    assert exc.value.status_code == 404
    assert provider_calls == []
    assert prediction_id not in ai_video._PREDICTIONS
