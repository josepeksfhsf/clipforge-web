"""Regression tests for resilient recovery of local job snapshots."""
import json
import time

import main


def test_restore_skips_valid_json_with_wrong_top_level_type(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    main.jobs.clear()
    for name, payload in (
        ("a" * 32, []),
        ("b" * 32, None),
        ("c" * 32, "not-an-object"),
        ("d" * 32, {"created": "not-a-timestamp", "status": "done"}),
        ("e" * 32, {"created": float("nan"), "status": "done"}),
        ("1" * 32, {"created": True, "status": "done"}),
        ("2" * 32, {"created": float("inf"), "status": "done"}),
        ("3" * 32, {"created": float("-inf"), "status": "done"}),
        ("4" * 32, {"created": 10**1000, "status": "done"}),
        ("6" * 32, {"created": time.time() + 3600, "status": "done"}),
    ):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "status.json").write_text(json.dumps(payload), encoding="utf-8")

    malformed = tmp_path / ("5" * 32)
    malformed.mkdir()
    (malformed / "status.json").write_text("{not-json", encoding="utf-8")

    # Completed snapshots must have a bounded list of clip objects.
    for name, clips in (
        ("7" * 32, "not-a-list"),
        ("8" * 32, []),
        ("9" * 32, [{}] * 13),
        ("0" * 32, ["not-an-object"]),
    ):
        folder = tmp_path / name
        folder.mkdir()
        payload = {"created": time.time(), "status": "done", "clips": clips}
        (folder / "status.json").write_text(json.dumps(payload), encoding="utf-8")

    main._restore_local_jobs()

    assert main.jobs == {}


def test_restore_keeps_valid_completed_snapshot(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    main.jobs.clear()
    name = "f" * 32
    folder = tmp_path / name
    folder.mkdir()
    (folder / "short_1.mp4").write_bytes(b"synthetic")
    snapshot = {
        "status": "done",
        "progress": 100,
        "message": "ready",
        "created": time.time(),
        "clips": [{}],
        "analysis": None,
    }
    (folder / "status.json").write_text(json.dumps(snapshot), encoding="utf-8")

    main._restore_local_jobs()

    assert main.jobs[name]["status"] == "done"
    assert main.jobs[name]["folder"] == str(folder)
    assert main.jobs[name]["copy_cache"] == {}


def test_restore_skips_unknown_job_states(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    main.jobs.clear()
    for name, state in (
        ("a" * 32, "pending"),
        ("b" * 32, "cancelled"),
        ("c" * 32, None),
    ):
        folder = tmp_path / name
        folder.mkdir()
        snapshot = {"created": time.time(), "status": state}
        (folder / "status.json").write_text(json.dumps(snapshot), encoding="utf-8")

    # A missing status is invalid too.
    folder = tmp_path / ("d" * 32)
    folder.mkdir()
    (folder / "status.json").write_text(
        json.dumps({"created": time.time()}), encoding="utf-8"
    )

    main._restore_local_jobs()

    assert main.jobs == {}


def test_restore_marks_interrupted_jobs_as_error(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    main.jobs.clear()

    for name, state in (("a" * 32, "queued"), ("b" * 32, "working")):
        folder = tmp_path / name
        folder.mkdir()
        snapshot = {
            "status": state,
            "progress": 45,
            "message": "processing",
            "created": time.time(),
        }
        (folder / "status.json").write_text(json.dumps(snapshot), encoding="utf-8")

    main._restore_local_jobs()

    assert set(main.jobs) == {"a" * 32, "b" * 32}
    for job in main.jobs.values():
        assert job["status"] == "error"
        assert job["progress"] == 0
        assert "servidor se reinició" in job["message"]
        assert job["copy_cache"] == {}

def test_restore_skips_invalid_public_job_metadata(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    main.jobs.clear()

    invalid_snapshots = (
        ("a" * 32, {"progress": -1, "message": "bad"}),
        ("b" * 32, {"progress": 101, "message": "bad"}),
        ("c" * 32, {"progress": True, "message": "bad"}),
        ("d" * 32, {"progress": "25", "message": "bad"}),
        ("e" * 32, {"progress": 25, "message": None}),
        ("f" * 32, {"progress": 25, "message": ["not", "text"]}),
        ("1" * 32, {"progress": 25, "message": "x" * 501}),
    )
    for name, fields in invalid_snapshots:
        folder = tmp_path / name
        folder.mkdir()
        snapshot = {
            "created": time.time(),
            "status": "error",
            "progress": 25,
            "message": "valid",
            **fields,
        }
        (folder / "status.json").write_text(json.dumps(snapshot), encoding="utf-8")

    main._restore_local_jobs()

    assert main.jobs == {}



def test_restore_skips_oversized_and_symlinked_snapshots(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    main.jobs.clear()

    oversized = tmp_path / ("a" * 32)
    oversized.mkdir()
    payload = {
        "created": time.time(),
        "status": "error",
        "progress": 0,
        "message": "too large",
        "padding": "x" * (main.MAX_JOB_SNAPSHOT_BYTES + 1),
    }
    (oversized / "status.json").write_text(json.dumps(payload), encoding="utf-8")

    linked = tmp_path / ("b" * 32)
    linked.mkdir()
    external = tmp_path / "outside-status.json"
    external.write_text(json.dumps({
        "created": time.time(),
        "status": "error",
        "progress": 0,
        "message": "must not be restored",
    }), encoding="utf-8")
    (linked / "status.json").symlink_to(external)

    main._restore_local_jobs()

    assert main.jobs == {}


def test_restore_skips_symlinked_job_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "ROOT", tmp_path)
    main.jobs.clear()

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "status.json").write_text(json.dumps({
        "status": "error",
        "progress": 0,
        "message": "must not be restored",
        "created": time.time(),
    }), encoding="utf-8")

    linked = tmp_path / ("a" * 32)
    linked.symlink_to(outside, target_is_directory=True)

    main._restore_local_jobs()

    assert linked.name not in main.jobs
