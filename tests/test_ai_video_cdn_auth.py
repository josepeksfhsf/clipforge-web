"""Regression: Replicate API credentials must not reach the media CDN."""
import ai_video


def test_download_does_not_forward_replicate_bearer_to_cdn(monkeypatch):
    class FakeReply:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, limit):
            return b"\x00\x00\x00\x00ftypisom"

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
    """A CDN redirect must not move the download to an untrusted origin."""
    from urllib.request import Request

    handler = ai_video._NoRedirect()
    redirected = handler.redirect_request(
        Request("https://replicate.delivery/video.mp4"),
        None,
        302,
        "Found",
        {},
        "https://attacker.example/collect",
    )
    assert redirected is None


def test_replicate_api_request_keeps_bearer_on_api_origin(monkeypatch):
    """The credential remains on the trusted API request, not media downloads."""
    class FakeReply:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, limit):
            return b'{"status":"succeeded"}'

    class InspectingOpener:
        def open(self, request, timeout):
            assert request.full_url == "https://api.replicate.com/v1/predictions/testprediction123"
            assert request.get_header("Authorization") == "Bearer test-api-token"
            return FakeReply()

    monkeypatch.setattr(ai_video, "_token", lambda: "test-api-token")
    monkeypatch.setattr(ai_video, "_OPENER", InspectingOpener())

    result = ai_video._replicate(
        "https://api.replicate.com/v1/predictions/testprediction123"
    )
    assert result == {"status": "succeeded"}


def test_download_rejects_untrusted_cdn_urls(monkeypatch):
    """Reject lookalike hosts and URL tricks before opening a network connection."""
    import pytest
    from fastapi import HTTPException

    class UnexpectedOpener:
        def open(self, request, timeout):
            pytest.fail("Untrusted CDN URL reached the network opener")

    monkeypatch.setattr(ai_video, "_OPENER", UnexpectedOpener())
    for url in (
        "http://replicate.delivery/video.mp4",
        "https://replicate.delivery.evil.example/video.mp4",
        "https://evilreplicate.delivery/video.mp4",
        "https://user@replicate.delivery/video.mp4",
        "https://replicate.delivery:443/video.mp4",
    ):
        with pytest.raises(HTTPException) as error:
            ai_video._download(url)
        assert error.value.status_code == 502


def test_download_caps_read_and_rejects_oversized_mp4(monkeypatch):
    """The media response is bounded before its MP4 signature is accepted."""
    import pytest
    from fastapi import HTTPException

    class OversizedReply:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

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
    """Owner endpoints must reject absent and incorrect shared owner keys."""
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
    """A correctly configured owner can pass the gate without a provider call."""
    from types import SimpleNamespace

    owner_key = "owner-test-key-32-bytes-long!!!!"
    monkeypatch.setattr(ai_video, "_token", lambda: "test-api-token")
    monkeypatch.setattr(ai_video, "_owner_key", lambda: owner_key)

    request = SimpleNamespace(headers={"x-clipforge-owner-key": owner_key})
    assert ai_video._require_owner(request) is None


def test_owner_key_minimum_is_32_utf8_bytes(monkeypatch):
    """The owner-key policy measures UTF-8 bytes rather than character count."""
    monkeypatch.setattr(ai_video, "_token", lambda: "test-api-token")
    monkeypatch.setattr(ai_video, "_owner_key", lambda: "a" * 31)
    assert not ai_video.ai_video_available()

    monkeypatch.setattr(ai_video, "_owner_key", lambda: "é" * 16)
    assert ai_video.ai_video_available()


def test_owner_only_ai_video_is_unavailable_without_provider_token(monkeypatch):
    """Missing provider configuration fails closed before accepting the owner key."""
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
