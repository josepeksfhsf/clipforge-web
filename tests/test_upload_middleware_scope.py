"""Regression tests for the upload-size middleware route boundary."""
import asyncio

import main
from starlette.requests import Request
from starlette.responses import JSONResponse


def test_upload_guard_does_not_intercept_other_methods_or_routes():
    async def check(method, path):
        scope = {
            "type": "http",
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode("ascii"),
            "query_string": b"",
            "headers": [],
            "server": ("testserver", 80),
            "client": ("testclient", 12345),
            "root_path": "",
        }
        request = Request(scope)
        called = False

        async def call_next(_request):
            nonlocal called
            called = True
            return JSONResponse({"passed": True})

        response = await main.reject_oversized_upload(request, call_next)
        assert response.status_code == 200
        assert response.body == b'{"passed":true}'
        assert called is True

    # GET requests and unrelated POST routes must not inherit the upload-only
    # Content-Length requirement or consume an upload semaphore slot.
    asyncio.run(check("GET", "/api/jobs"))
    asyncio.run(check("POST", "/api/health"))
