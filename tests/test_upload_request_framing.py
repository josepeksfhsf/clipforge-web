"""Upload request framing regressions: only fixed-size multipart bodies are accepted."""
import asyncio

from starlette.requests import Request
from starlette.responses import Response

import main


def test_jobs_upload_rejects_transfer_encoding_even_with_content_length():
    request = Request({
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/jobs",
        "raw_path": b"/api/jobs",
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"content-length", b"128"),
            (b"transfer-encoding", b"chunked"),
        ],
        "client": ("testclient", 12345),
        "server": ("testserver", 80),
    })
    downstream_called = []

    async def call_next(_request):
        downstream_called.append(True)
        return Response("unexpected")

    response = asyncio.run(main.reject_oversized_upload(request, call_next))

    assert response.status_code == 400
    assert b"Transfer-Encoding" in response.body
    assert downstream_called == []


def test_jobs_upload_rejects_duplicate_content_length_before_parser():
    request = Request({
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/jobs",
        "raw_path": b"/api/jobs",
        "query_string": b"",
        "root_path": "",
        "headers": [
            (b"content-length", b"128"),
            (b"content-length", b"128"),
        ],
        "client": ("testclient", 12345),
        "server": ("testserver", 80),
    })
    downstream_called = []

    async def call_next(_request):
        downstream_called.append(True)
        return Response("unexpected")

    response = asyncio.run(main.reject_oversized_upload(request, call_next))

    assert response.status_code == 411
    assert b"unico Content-Length" in response.body
    assert downstream_called == []
