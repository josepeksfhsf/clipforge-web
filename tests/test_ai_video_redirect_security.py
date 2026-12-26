"""Offline regression tests for redirect handling on the Replicate media CDN."""

import urllib.request

import ai_video


def test_media_download_opener_disables_redirect_following():
    """A trusted CDN response must not redirect the downloader to another host."""
    handlers = [handler for handler in ai_video._OPENER.handlers
                if isinstance(handler, ai_video._NoRedirect)]
    assert len(handlers) == 1

    request = urllib.request.Request("https://replicate.delivery/video.mp4")
    redirected = handlers[0].redirect_request(
        request,
        fp=None,
        code=302,
        msg="Found",
        headers={},
        newurl="https://attacker.example/collect",
    )
    assert redirected is None
