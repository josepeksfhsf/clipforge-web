"""Regression: Replicate API credentials must not reach the media CDN."""
import ai_video


def test_download_does_not_forward_replicate_bearer_to_cdn(monkeypatch):
    class FakeReply:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, limit): return b"\x00\x00\x00\x00ftypisom"

    class InspectingOpener:
        def open(self, request, timeout):
            assert request.full_url == "https://replicate.delivery/video.mp4"
            assert request.get_header("Authorization") is None
            assert "Authorization" not in request.unredirected_hdrs
            return FakeReply()

    monkeypatch.setattr(ai_video, "_token", lambda: "test-secret-that-must-not-leak")
    monkeypatch.setattr(ai_video, "_OPENER", InspectingOpener())
    data = ai_video._download("https://replicate.delivery/video.mp4")
    assert data[4:8] == b"ftyp"


def test_replicate_cdn_opener_rejects_redirects():
    from urllib.request import Request
    handler = ai_video._NoRedirect()
    redirected = handler.redirect_request(Request("https://replicate.delivery/video.mp4"),
        None, 302, "Found", {}, "https://attacker.example/collect")
    assert redirected is None


def test_replicate_api_request_keeps_bearer_on_api_origin(monkeypatch):
    class FakeReply:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, limit): return b'{"status":"succeeded"}'

    class InspectingOpener:
        def open(self, request, timeout):
            assert request.full_url == "https://api.replicate.com/v1/predictions/testprediction123"
            assert request.get_header("Authorization") == "Bearer test-api-token"
            return FakeReply()

    monkeypatch.setattr(ai_video, "_token", lambda: "test-api-token")
    monkeypatch.setattr(ai_video, "_OPENER", InspectingOpener())
    result = ai_video._replicate("https://api.replicate.com/v1/predictions/testprediction123")
    assert result == {"status": "succeeded"}


def test_replicate_api_helper_rejects_untrusted_destinations_before_sending_bearer(monkeypatch):
    import pytest
    from fastapi import HTTPException

    class UnexpectedOpener:
        def open(self, request, timeout):
            pytest.fail("Untrusted destination must never receive the Replicate bearer")

    monkeypatch.setattr(ai_video, "_token", lambda: "test-api-token")
    monkeypatch.setattr(ai_video, "_OPENER", UnexpectedOpener())
    urls = (
        "https://attacker.example/v1/predictions/testprediction123",
        "http://api.replicate.com/v1/predictions/testprediction123",
        "https://user@api.replicate.com/v1/predictions/testprediction123",
        "https://api.replicate.com:443/v1/predictions/testprediction123",
        "https://api.replicate.com/v1/predictions/testprediction123?next=https://attacker.example",
        "https://api.replicate.com.evil.example/v1/predictions/testprediction123",
        "https://api.replicate.com/v1/users",
        "https://api.replicate.com/v1/predictions/short",
        "https://api.replicate.com/v1/predictions/testprediction123/extra",
        "https://api.replicate.com/v1/models/other/model/predictions",
        "https://api.replicate.com/v1/models/wan-video/wan-2.2-t2v-fast/predictions/extra",
    )
    for url in urls:
        with pytest.raises(HTTPException) as error:
            ai_video._replicate(url)
        assert error.value.status_code == 502


def test_download_rejects_untrusted_cdn_urls(monkeypatch):
    import pytest
    from fastapi import HTTPException

    class UnexpectedOpener:
        def open(self, request, timeout):
            pytest.fail("Untrusted CDN URL reached the network opener")

    monkeypatch.setattr(ai_video, "_OPENER", UnexpectedOpener())
    for url in ("http://replicate.delivery/video.mp4",
        "https://replicate.delivery.evil.example/video.mp4",
        "https://attacker.replicate.delivery/video.mp4",
        "https://evilreplicate.delivery/video.mp4",
        "https://user@replicate.delivery/video.mp4",
        "https://replicate.delivery:443/video.mp4"):
        with pytest.raises(HTTPException) as error:
            ai_video._download(url)
        assert error.value.status_code == 502


def test_download_caps_read_and_rejects_oversized_mp4(monkeypatch):
    import pytest
    from fastapi import HTTPException

    class OversizedReply:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, limit):
            assert limit == 13
            return b"\x00\x00\x00\x00ftyp" + b"12345"

    class InspectingOpener:
        def open(self, request, timeout):
            assert request.full_url == "https://replicate.delivery/video.mp4"
            assert request.get_header("Authorization") is None
            return OversizedReply()

    monkeypatch.setattr(ai_video, "MAX_VIDEO_BYTES", 12)
    monkeypatch.setattr(ai_video, "_OPENER", InspectingOpener())
    with pytest.raises(HTTPException) as error:
        ai_video._download("https://replicate.delivery/video.mp4")
    assert error.value.status_code == 502


def test_owner_only_ai_video_rejects_missing_or_wrong_key(monkeypatch):
    from types import SimpleNamespace
    import pytest
    from fastapi import HTTPException

    owner_key = "owner-test-key-32-bytes-long!!!!"
    monkeypatch.setattr(ai_video, "_token", lambda: "test-api-token")
    monkeypatch.setattr(ai_video, "_owner_key", lambda: owner_key)
    for supplied in ("", "wrong-owner-key"):
        request = SimpleNamespace(headers={"x-clipforge-owner-key": supplied})
        with pytest.raises(HTTPException) as error:
            ai_video._require_owner(request)
        assert error.value.status_code == 403


def test_owner_only_ai_video_accepts_configured_owner_key(monkeypatch):
    from types import SimpleNamespace
    owner_key = "owner-test-key-32-bytes-long!!!!"
    monkeypatch.setattr(ai_video, "_token", lambda: "test-api-token")
    monkeypatch.setattr(ai_video, "_owner_key", lambda: owner_key)
    request = SimpleNamespace(headers={"x-clipforge-owner-key": owner_key})
    assert ai_video._require_owner(request) is None


def test_owner_key_minimum_is_32_utf8_bytes(monkeypatch):
    monkeypatch.setattr(ai_video, "_token", lambda: "test-api-token")
    monkeypatch.setattr(ai_video, "_owner_key", lambda: "a" * 31)
    assert not ai_video.ai_video_available()
    monkeypatch.setattr(ai_video, "_owner_key", lambda: "é" * 16)
    assert ai_video.ai_video_available()


def test_owner_only_ai_video_is_unavailable_without_provider_token(monkeypatch):
    from types import SimpleNamespace
    import pytest
    from fastapi import HTTPException

    owner_key = "owner-test-key-32-bytes-long!!!!"
    monkeypatch.setattr(ai_video, "_token", lambda: "")
    monkeypatch.setattr(ai_video, "_owner_key", lambda: owner_key)
    request = SimpleNamespace(headers={"x-clipforge-owner-key": owner_key})
    with pytest.raises(HTTPException) as error:
        ai_video._require_owner(request)
    assert error.value.status_code == 503


def test_prediction_rejects_valid_looking_id_not_created_by_this_app(monkeypatch):
    import pytest
    from fastapi import HTTPException

    monkeypatch.setattr(ai_video, "_PREDICTIONS", {})
    class UnexpectedReplicateCall:
        def __call__(self, *args, **kwargs):
            pytest.fail("Unregistered prediction ID must not reach Replicate")
    monkeypatch.setattr(ai_video, "_replicate", UnexpectedReplicateCall())

    with pytest.raises(HTTPException) as error:
        ai_video._prediction("abcdefghij1234")
    assert error.value.status_code == 404


def test_prediction_allows_id_registered_after_create(monkeypatch):
    monkeypatch.setattr(ai_video, "_PREDICTIONS", {"abcdefghij1234": ai_video.time.time()})
    monkeypatch.setattr(ai_video, "_replicate", lambda url: {"status": "succeeded"})
    assert ai_video._prediction("abcdefghij1234") == {"status": "succeeded"}


def test_prediction_expires_old_registered_id_without_calling_provider(monkeypatch):
    import pytest
    from fastapi import HTTPException

    monkeypatch.setattr(ai_video, "_PREDICTIONS", {
        "abcdefghij1234": ai_video.time.time() - ai_video._PREDICTION_TTL_SECONDS - 1
    })
    class UnexpectedReplicateCall:
        def __call__(self, *args, **kwargs):
            pytest.fail("Expired prediction ID must not reach Replicate")
    monkeypatch.setattr(ai_video, "_replicate", UnexpectedReplicateCall())

    with pytest.raises(HTTPException) as error:
        ai_video._prediction("abcdefghij1234")
    assert error.value.status_code == 404
    assert "abcdefghij1234" not in ai_video._PREDICTIONS


def test_prediction_registration_prunes_expired_entries(monkeypatch):
    now = ai_video.time.time()
    monkeypatch.setattr(ai_video, "_PREDICTIONS", {
        "expiredid123": now - ai_video._PREDICTION_TTL_SECONDS - 1,
        "activeid1234": now - 10,
    })
    monkeypatch.setattr(ai_video, "_replicate", lambda url: {"status": "succeeded"})
    assert ai_video._prediction("activeid1234") == {"status": "succeeded"}
    assert "expiredid123" not in ai_video._PREDICTIONS
    assert "activeid1234" in ai_video._PREDICTIONS


def test_replicate_create_endpoint_keeps_bearer_on_exact_model_path(monkeypatch):
    class FakeReply:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, limit): return b'{"id":"abcdefghij1234"}'

    class InspectingOpener:
        def open(self, request, timeout):
            assert request.full_url == ai_video.CREATE_URL
            assert request.get_method() == "POST"
            assert request.get_header("Authorization") == "Bearer test-api-token"
            return FakeReply()

    monkeypatch.setattr(ai_video, "_token", lambda: "test-api-token")
    monkeypatch.setattr(ai_video, "_OPENER", InspectingOpener())
    result = ai_video._replicate(
        ai_video.CREATE_URL,
        {"input": {"prompt": "test", "aspect_ratio": "9:16"}},
    )
    assert result == {"id": "abcdefghij1234"}


def test_prediction_expires_at_exact_ttl_boundary(monkeypatch):
    """A prediction is expired once its age reaches the configured TTL."""
    import pytest
    from fastapi import HTTPException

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

    with pytest.raises(HTTPException) as error:
        ai_video._prediction(prediction_id)

    assert error.value.status_code == 404
    assert provider_calls == []
    assert prediction_id not in ai_video._PREDICTIONS
