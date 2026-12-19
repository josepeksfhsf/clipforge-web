"""Regression tests for rejecting unsupported upload extensions before writing files."""
from fastapi.testclient import TestClient

import main


def test_unsupported_upload_extensions_leave_no_job_or_partial_file(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    main.jobs.clear()

    with TestClient(main.app) as client:
        for filename in ("payload.txt", "payload"):
            response = client.post(
                "/api/jobs",
                data={"rights": "true", "length": "15", "count": "1"},
                files={"file": (filename, b"valid-sized-payload", "application/octet-stream")},
            )
            assert response.status_code == 400
            assert response.json()["detail"] == "Formato no admitido."
            assert main.jobs == {}
            assert list(tmp_path.iterdir()) == []
            assert main.incoming_slots.acquire(blocking=False) is True
            main.incoming_slots.release()
