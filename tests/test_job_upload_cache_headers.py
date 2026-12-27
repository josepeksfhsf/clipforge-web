"""HTTP regressions: rejected job uploads must never be cached."""
from fastapi.testclient import TestClient
import pytest

import main


@pytest.mark.parametrize(
    ("content_length", "expected_status"),
    [
        ("NaN", 411),
        ("-1", 411),
        (str(main.MAX_BYTES + 1024 * 1024 + 1), 413),
    ],
)
def test_rejected_job_upload_is_private_no_store(content_length, expected_status):
    # Invalid and oversized uploads are rejected by middleware before multipart parsing.
    with TestClient(main.app) as client:
        response = client.post(
            "/api/jobs",
            content=b"not-a-valid-multipart-body",
            headers={
                "content-type": "multipart/form-data; boundary=clipforge-test",
                "content-length": content_length,
            },
        )

    assert response.status_code == expected_status
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["pragma"] == "no-cache"
