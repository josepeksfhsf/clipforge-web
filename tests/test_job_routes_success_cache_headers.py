"""Regression tests for successful private job media responses."""
from fastapi.testclient import TestClient

import main


def test_successful_clip_download_is_never_cached(monkeypatch, tmp_path):
    job_id = "a" * 32
    folder = tmp_path / job_id
    folder.mkdir()
    media = folder / "short_1.mp4"
    media.write_bytes(b"test-mp4-bytes")
    monkeypatch.setattr(
        main,
        "jobs",
        {
            job_id: {
                "status": "done",
                "folder": str(folder),
                "clips": [{"name": "Short 1", "ordinal": 1}],
            }
        },
    )

    with TestClient(main.app) as client:
        response = client.get(f"/api/jobs/{job_id}/clips/1")

    assert response.status_code == 200
    assert response.content == b"test-mp4-bytes"
    assert response.headers["cache-control"] == "private, no-store"


def test_successful_bundle_download_is_never_cached(monkeypatch, tmp_path):
    job_id = "b" * 32
    folder = tmp_path / job_id
    folder.mkdir()
    (folder / "short_1.mp4").write_bytes(b"test-mp4-bytes")
    monkeypatch.setattr(
        main,
        "jobs",
        {
            job_id: {
                "status": "done",
                "folder": str(folder),
                "clips": [{"name": "Short 1", "ordinal": 1}],
            }
        },
    )

    with TestClient(main.app) as client:
        response = client.get(f"/api/jobs/{job_id}/bundle")

    assert response.status_code == 200
    assert response.content.startswith(b"PK")
    assert response.headers["cache-control"] == "private, no-store"
