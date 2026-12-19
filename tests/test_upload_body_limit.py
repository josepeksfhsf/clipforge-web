"""Regression for the streamed upload byte limit, independent of Content-Length."""
from fastapi.testclient import TestClient

import main


def test_upload_rejects_body_over_file_limit_and_cleans_reservation(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main, "MAX_BYTES", 4)
    main.jobs.clear()

    with TestClient(main.app) as client:
        response = client.post(
            "/api/jobs",
            data={"rights": "true", "length": "15", "count": "1"},
            files={"file": ("oversized.mp4", b"12345", "video/mp4")},
        )

    assert response.status_code == 413
    assert main.jobs == {}
    assert list(tmp_path.iterdir()) == []
    assert main.incoming_slots.acquire(blocking=False) is True
    main.incoming_slots.release()
