"""Regression tests for the upload size guard before multipart parsing."""
import asyncio

import pytest
from starlette.requests import Request

import main


@pytest.mark.parametrize(
    ("headers", "expected_status"),
    [
        ([], 411),
        ([(b"content-length", b"unknown")], 411),
        ([(b"content-length", str(main.MAX_BYTES + 1).encode())], 413),
    ],
)
def test_upload_guard_rejects_invalid_or_oversized_length_before_endpoint(
    headers, expected_status
):
    request = Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/jobs",
            "raw_path": b"/api/jobs",
            "query_string": b"",
            "headers": headers,
            "scheme": "http",
            "server": ("testserver", 80),
            "client": ("testclient", 50000),
        }
    )
    downstream_called = False

    async def call_next(_request):
        nonlocal downstream_called
        downstream_called = True
        raise AssertionError("multipart endpoint must not run for rejected uploads")

    response = asyncio.run(main.reject_oversized_upload(request, call_next))

    assert response.status_code == expected_status
    assert downstream_called is False
