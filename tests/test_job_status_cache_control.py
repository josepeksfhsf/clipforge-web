"""Regression tests for private caching of job status and downloadable artifacts."""
from fastapi.testclient import TestClient

import main


def test_job_status_response_is_private_and_not_cached(monkeypatch):
    job_id = "a" * 32
    monkeypatch.setitem(
        main.jobs,
        job_id,
        {
            "status": "working",
            "progress": 42,
            "message": "Procesando video",
            "clips": [],
            "analysis": None,
        },
    )

    response = TestClient(main.app).get(f"/api/jobs/{job_id}")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    assert response.json()["progress"] == 42


def test_job_social_copy_response_is_private_and_not_cached(monkeypatch):
    job_id = "d" * 32
    cached_copy = {"title": "Clip privado", "description": "Texto de prueba"}
    monkeypatch.setitem(
        main.jobs,
        job_id,
        {
            "status": "done",
            "clips": [{"ordinal": 1}],
            "copy_cache": {(1, "youtube", "intriga", ""): cached_copy},
            "topic_hint": "",
        },
    )

    response = TestClient(main.app).post(
        f"/api/jobs/{job_id}/copy",
        json={"number": 1, "platform": "youtube", "style": "intriga", "topic": ""},
    )

    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    assert response.json() == cached_copy


def test_individual_clip_download_is_private_and_not_cached(monkeypatch, tmp_path):
    job_id = "e" * 32
    clip_path = tmp_path / "short_1.mp4"
    clip_path.write_bytes(b"fake-mp4-for-response-test")
    monkeypatch.setitem(
        main.jobs,
        job_id,
        {
            "status": "done",
            "folder": str(tmp_path),
            "clips": [{"ordinal": 1}],
        },
    )

    response = TestClient(main.app).get(f"/api/jobs/{job_id}/clips/1")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    assert response.content == b"fake-mp4-for-response-test"


def test_bundle_download_is_private_and_not_cached(monkeypatch, tmp_path):
    job_id = "f" * 32
    (tmp_path / "short_1.mp4").write_bytes(b"fake-mp4-for-zip-test")
    monkeypatch.setitem(
        main.jobs,
        job_id,
        {
            "status": "done",
            "folder": str(tmp_path),
            "clips": [{"ordinal": 1}],
        },
    )

    response = TestClient(main.app).get(f"/api/jobs/{job_id}/bundle")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["content-type"].startswith("application/zip")
