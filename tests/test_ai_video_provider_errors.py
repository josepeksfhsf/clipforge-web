"""Offline regression tests for Replicate HTTP error classification."""
import urllib.error

import pytest
from fastapi import HTTPException

import ai_video


class RaisingOpener:
    def __init__(self, status):
        self.status = status

    def open(self, request, timeout):
        raise urllib.error.HTTPError(
            request.full_url,
            self.status,
            "provider response",
            hdrs=None,
            fp=None,
        )


@pytest.mark.parametrize("status", [400, 401, 422, 429])
def test_replicate_client_errors_are_definite_rejections(monkeypatch, status):
    monkeypatch.setattr(ai_video, "_OPENER", RaisingOpener(status))

    with pytest.raises(ai_video._ProviderRejected):
        ai_video._replicate(ai_video.CREATE_URL, {"input": {"prompt": "test"}})


@pytest.mark.parametrize("status", [500, 502, 503])
def test_replicate_server_errors_remain_ambiguous(monkeypatch, status):
    monkeypatch.setattr(ai_video, "_OPENER", RaisingOpener(status))

    with pytest.raises(HTTPException) as error:
        ai_video._replicate(ai_video.CREATE_URL, {"input": {"prompt": "test"}})

    assert error.value.status_code == 502
