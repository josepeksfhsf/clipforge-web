"""Regression tests for upload requests without a trustworthy Content-Length."""
import asyncio

import pytest
from fastapi import Request
from starlette.responses import Response

import main


@pytest.mark.parametrize(
    "headers",
    [
        [],
        [(b"content-length", b"chunked")],
        [(b"content-length", b"+1024")],
        [(b"content-length", b"12  ")],
        [(b"content-length", b"\xff")],
    ],
    ids=["missing", "chunked", "signed", "whitespace", "non-ascii"],
)
def test_upload_rejects_unknown_or_malformed_content_length_before_parsing(
    monkeypatch, headers
):
    called = False

    async def call_next(_request):
        nonlocal called
        called = True
        return Response("unexpected")

    request = Request(
        {
            "type": "http",
            "method": "POST",
            "scheme": "http",
            "path": "/api/jobs",
            "raw_path": b"/api/jobs",
            "query_string": b"",
            "headers": headers,
            "server": ("test", 80),
            "client": ("test", 1234),
        }
    )

    response = asyncio.run(main.reject_oversized_upload(request, call_next))

    assert response.status_code == 411
    assert called is False
