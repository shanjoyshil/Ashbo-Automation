"""Phase 2 Persistence, Atomic Storage & SQLite WAL Job Store Tests."""

import sqlite3
import threading
from pathlib import Path

from core import job_store
from core.storage import atomic_write_json, read_json_safe


def test_atomic_write_json_concurrent_threads(tmp_path: Path):
    target = tmp_path / "concurrent.json"
    errors = []

    def writer(worker_id: int):
        try:
            for step in range(10):
                atomic_write_json(target, {"worker": worker_id, "step": step, "items": list(range(20))})
                data = read_json_safe(target)
                assert isinstance(data, dict)
                assert "worker" in data and "step" in data
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(i,)) for i in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    final_data = read_json_safe(target)
    assert isinstance(final_data, dict)
    assert len(final_data["items"]) == 20


def test_sqlite_wal_job_store_and_ttl(tmp_path: Path):
    db_file = tmp_path / "state.db"
    job_store.save_job("ir_evening", "job1", {"status": "running", "emails_read": 5}, db_path=db_file)

    with sqlite3.connect(str(db_file)) as conn:
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
    assert str(mode).lower() == "wal"

    loaded = job_store.load_job("ir_evening", "job1", db_path=db_file)
    assert loaded == {"status": "running", "emails_read": 5}

    job_store.save_cached_run("ir_evening", "run_old", {"ok": True}, db_path=db_file, ttl_seconds=3600)
    assert job_store.load_cached_run("ir_evening", "run_old", db_path=db_file) == {"ok": True}

    # Force TTL expiration on next write
    job_store.save_cached_run("ir_evening", "run_new", {"ok": True}, db_path=db_file, ttl_seconds=-1)
    assert job_store.load_cached_run("ir_evening", "run_old", db_path=db_file) is None


def test_ir_evening_cache_survives_memory_clear(tmp_path: Path, monkeypatch):
    import processes.ir_evening.service as ev_svc

    db_file = tmp_path / "ev_state.db"
    monkeypatch.setattr(job_store, "DEFAULT_DB_PATH", db_file)
    monkeypatch.setattr(
        ev_svc,
        "save_cached_run",
        lambda ns, rid, payload: job_store.save_cached_run(ns, rid, payload, db_path=db_file),
    )
    monkeypatch.setattr(
        ev_svc,
        "load_cached_run",
        lambda ns, rid: job_store.load_cached_run(ns, rid, db_path=db_file),
    )

    ev_svc.save_cached_run("ir_evening", "run_abc", {"run_id": "run_abc", "prepaid_count": 3})
    ev_svc._EVENING_RUN_CACHE.clear()

    restored = ev_svc.IREveningService.get_cached_run("run_abc")
    assert restored is not None
    assert restored["prepaid_count"] == 3


def test_credit_limit_progress_survives_memory_clear(tmp_path: Path, monkeypatch):
    import processes.credit_limit.progress_tracker as pt

    db_file = tmp_path / "cl_state.db"
    monkeypatch.setattr(
        pt,
        "db_save_job",
        lambda jt, jid, payload, status=None: job_store.save_job(jt, jid, payload, status=status, db_path=db_file),
    )
    monkeypatch.setattr(
        pt,
        "db_load_job",
        lambda jt, jid: job_store.load_job(jt, jid, db_path=db_file),
    )

    state = pt.create_job(total_emails=42)
    pt.mark_completed(
        state.job_id,
        output_path=str(tmp_path / "out.xlsx"),
        filename="out.xlsx",
        total_emails=42,
        processed_emails=42,
        total_numbers=10,
        unique_numbers=8,
    )

    # Simulate server restart by clearing RAM store
    with pt._lock:
        pt._progress_store.clear()

    restored = pt.get_progress(state.job_id)
    assert restored is not None
    assert restored.status.value == "completed"
    assert restored.unique_numbers == 8
    assert restored.filename == "out.xlsx"
