"""Tests for the built-in background research retention scheduler."""

import asyncio
from pathlib import Path

import pytest

from services.api.adaptive.storage import LearnerStorage
from services.api.research.scheduler import RetentionScheduler


def test_retention_scheduler_is_disabled_by_default_outside_worker(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("QORA_RETENTION_SCHEDULER_ENABLED", raising=False)
    assert RetentionScheduler().enabled is False


def test_retention_scheduler_runs_and_stops_cleanly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db_file = tmp_path / "sched.db"
    monkeypatch.setenv("QORA_DB_PATH", str(db_file))
    storage = LearnerStorage(db_path=db_file)
    assert len(storage.list_retention_cleanup_logs()) == 0

    async def _run() -> None:
        sched = RetentionScheduler(
            enabled=True,
            interval_seconds=60,
            dry_run=True,
            run_on_startup=True,
        )
        await sched.start()
        await asyncio.sleep(0.15)
        await sched.stop()

    asyncio.run(_run())
    logs = storage.list_retention_cleanup_logs()
    assert len(logs) >= 1
    assert logs[0].dry_run is True
    assert logs[0].status == "success"
