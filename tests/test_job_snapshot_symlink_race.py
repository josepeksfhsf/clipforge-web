"""Regression tests for symlink swaps during local job snapshot recovery."""
import json
import os
import shutil
import time

import main


def _snapshot():
    return {
        "status": "error",
        "progress": 0,
        "message": "safe fixture",
        "created": time.time(),
        "clips": [],
        "analysis": None,
        "topic_hint": "safe",
        "output_quality": "720",
    }


def _prepare_root(tmp_path):
    root = tmp_path / "root"
    folder = root / ("c" * 32)
    folder.mkdir(parents=True)
    (folder / "status.json").write_text(json.dumps(_snapshot()), encoding="utf-8")
    return root, folder


def test_restore_rejects_job_directory_replaced_by_symlink_before_open(monkeypatch, tmp_path):
    root, folder = _prepare_root(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "status.json").write_text(json.dumps(_snapshot()), encoding="utf-8")
    job_id = folder.name
    real_open = os.open
    swapped = False

    def racing_open(path, flags, *args, **kwargs):
        nonlocal swapped
        if path == job_id and kwargs.get("dir_fd") is not None and not swapped:
            swapped = True
            shutil.rmtree(folder)
            folder.symlink_to(outside, target_is_directory=True)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(main, "ROOT", root)
    monkeypatch.setattr(main, "jobs", {})
    monkeypatch.setattr(main.os, "open", racing_open)

    main._restore_local_jobs()

    assert swapped
    assert job_id not in main.jobs


def test_restore_rejects_snapshot_replaced_by_symlink_before_open(monkeypatch, tmp_path):
    root, folder = _prepare_root(tmp_path)
    outside = tmp_path / "outside.json"
    outside.write_text(json.dumps(_snapshot()), encoding="utf-8")
    job_id = folder.name
    real_open = os.open
    swapped = False

    def racing_open(path, flags, *args, **kwargs):
        nonlocal swapped
        if path == "status.json" and kwargs.get("dir_fd") is not None and not swapped:
            swapped = True
            (folder / "status.json").unlink()
            (folder / "status.json").symlink_to(outside)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(main, "ROOT", root)
    monkeypatch.setattr(main, "jobs", {})
    monkeypatch.setattr(main.os, "open", racing_open)

    main._restore_local_jobs()

    assert swapped
    assert job_id not in main.jobs
