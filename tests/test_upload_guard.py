"""Regression tests for the upload-size middleware's fail-closed header handling."""
import asyncio

import pytest
from starlette.requests import Request

import main


@pytest.mark.parametrize(
    "headers",
    [
        [],
        [(b"content-length", b"not-a-number")],
        [(b"content-length", b"1" * 21)],
        [(b"content-length", "１２３".encode("utf-8"))],
    ],
)
def test_upload_guard_rejects_missing_or_malformed_content_length_before_body_parse(headers):
    """Unknown or ambiguous request sizes must be rejected before FastAPI parses multipart data."""
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/jobs",
        "raw_path": b"/api/jobs",
        "query_string": b"",
        "headers": headers,
        "server": ("testserver", 80),
        "client": ("127.0.0.1", 12345),
    }
    request = Request(scope)
    downstream_called = False

    async def call_next(_request):
        nonlocal downstream_called
        downstream_called = True
        pytest.fail("The upload body must not be parsed when Content-Length is invalid.")

    async def exercise_middleware():
        return await main.reject_oversized_upload(request, call_next)

    response = asyncio.run(exercise_middleware())

    assert response.status_code == 411
    assert downstream_called is False
