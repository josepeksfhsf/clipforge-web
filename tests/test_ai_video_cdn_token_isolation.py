"""Regression: private Replicate credentials must never reach the media CDN."""
import ai_video


def test_download_does_not_forward_replicate_bearer_to_cdn(monkeypatch):
    class FakeReply:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, limit):
            assert limit == ai_video.MAX_VIDEO_BYTES + 1
            return b"\\x00\\x00\\x00\\x00ftypisom"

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
