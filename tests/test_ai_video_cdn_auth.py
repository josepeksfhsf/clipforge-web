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
            # urllib stores add_unredirected_header() separately from normal headers.
            # Inspect both collections so the regression cannot miss that code path.
            all_headers = {
                key.lower(): value
                for key, value in (
                    list(request.header_items())
                    + list(request.unredirected_hdrs.items())
                )
            }
            assert "authorization" not in all_headers
            assert request.get_header("Authorization") is None
            return FakeReply()

    monkeypatch.setattr(ai_video, "_token", lambda: "test-secret-that-must-not-leak")
    monkeypatch.setattr(ai_video, "_OPENER", InspectingOpener())

    data = ai_video._download("https://replicate.delivery/video.mp4")
    assert data[4:8] == b"ftyp"
