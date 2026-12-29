"""Security regressions for Replicate media delivery."""
import pytest
from fastapi import HTTPException

import ai_video


def test_delivery_download_does_not_forward_replicate_bearer(monkeypatch):
    monkeypatch.setenv("REPLICATE_API_TOKEN", "replicate-secret-test-token")
    captured = {}
    payload = b"\x00\x00\x00\x18ftypisom00000000"

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self, limit):
            assert limit == ai_video.MAX_VIDEO_BYTES + 1
            return payload

    class Opener:
        def open(self, request, timeout):
            captured["url"] = request.full_url
            captured["authorization"] = request.get_header("Authorization")
            captured["timeout"] = timeout
            return Reply()

    monkeypatch.setattr(ai_video, "_OPENER", Opener())

    result = ai_video._download("https://delivery.replicate.delivery/test-output.mp4")

    assert result == payload
    assert captured["url"].startswith("https://delivery.replicate.delivery/")
    assert captured["authorization"] is None
    assert captured["timeout"] == 60


@pytest.mark.parametrize(
    "url",
    [
        "http://delivery.replicate.delivery/video.mp4",
        "https://replicate.delivery.evil.example/video.mp4",
        "https://evilreplicate.delivery/video.mp4",
        "https://user:password@delivery.replicate.delivery/video.mp4",
        "https://delivery.replicate.delivery:8443/video.mp4",
    ],
)
def test_delivery_download_rejects_untrusted_url_before_network(monkeypatch, url):
    class ForbiddenOpener:
        def open(self, *args, **kwargs):
            pytest.fail("untrusted delivery URL must be rejected before network access")

    monkeypatch.setattr(ai_video, "_OPENER", ForbiddenOpener())

    with pytest.raises(HTTPException) as exc:
        ai_video._download(url)

    assert exc.value.status_code == 502
