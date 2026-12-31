"""Security regression: never forward Replicate API credentials to its delivery CDN."""
import ai_video


class _Reply:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self, limit):
        return b"\x00\x00\x00\x18ftypisom"


def test_video_download_does_not_forward_replicate_bearer_token(monkeypatch):
    requests = []

    class _Opener:
        def open(self, request, timeout):
            requests.append((request, timeout))
            return _Reply()

    monkeypatch.setenv("REPLICATE_API_TOKEN", "test-secret-that-must-not-leak")
    monkeypatch.setattr(ai_video, "_OPENER", _Opener())
    monkeypatch.setattr(ai_video, "_DOWNLOAD_SLOT", __import__("threading").BoundedSemaphore(1))

    result = ai_video._download("https://replicate.delivery/example/output.mp4")

    assert result[4:8] == b"ftyp"
    assert len(requests) == 1
    request, timeout = requests[0]
    assert timeout == 60
    assert request.get_header("Authorization") is None
    assert request.get_header("Proxy-authorization") is None
