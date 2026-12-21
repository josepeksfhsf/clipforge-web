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
