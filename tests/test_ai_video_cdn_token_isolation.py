"""Regression tests for Replicate media CDN credential isolation."""
import ai_video
import pytest
from fastapi import HTTPException


def test_download_does_not_forward_replicate_bearer_to_cdn(monkeypatch):
    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, limit):
            return bytes([0, 0, 0, 0]) + b"ftypisom"

    class InspectingOpener:
        def open(self, request, timeout):
            assert request.full_url == "https://replicate.delivery/video.mp4"
            assert request.get_header("Authorization") is None
            assert "Authorization" not in request.unredirected_hdrs
            return Reply()

    monkeypatch.setattr(ai_video, "_token", lambda: "test-secret-must-not-leak")
    monkeypatch.setattr(ai_video, "_OPENER", InspectingOpener())
    assert ai_video._download("https://replicate.delivery/video.mp4")[4:8] == b"ftyp"


@pytest.mark.parametrize(
    "url",
    [
        "http://replicate.delivery/video.mp4",
        "https://replicate.delivery.evil.example/video.mp4",
        "https://evilreplicate.delivery/video.mp4",
        "https://user@replicate.delivery/video.mp4",
        "https://replicate.delivery:443/video.mp4",
        "https://cdn.replicate.delivery/video.mp4",
        "https://replicate.delivery./video.mp4",
        "https://replicate%2edelivery/video.mp4",
        "https://replicate。delivery/video.mp4",
    ],
)
def test_download_rejects_untrusted_cdn_hosts_before_network(url, monkeypatch):
    class UnexpectedOpener:
        def open(self, request, timeout):
            pytest.fail("Untrusted CDN URL reached the network opener")

    monkeypatch.setattr(ai_video, "_OPENER", UnexpectedOpener())
    with pytest.raises(HTTPException) as error:
        ai_video._download(url)
    assert error.value.status_code == 502


def test_download_redirect_handler_refuses_cross_origin_redirects():
    """A trusted CDN response must not redirect the downloader to another host."""
    import urllib.request

    handler = ai_video._NoRedirect()
    request = urllib.request.Request("https://replicate.delivery/video.mp4")
    redirected = handler.redirect_request(
        request,
        None,
        302,
        "Found",
        {},
        "https://attacker.example/collect",
    )
    assert redirected is None
