"""Built-in asyncio background scheduler for automated research data retention."""

import asyncio
from contextlib import suppress
import logging
import os

from packages.schema.adaptive import RetentionCleanupRequest
from services.api.adaptive.storage import LearnerStorage
from services.api.research.retention import run_retention_cleanup

logger = logging.getLogger("qora.retention.scheduler")


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int, *, minimum: int = 60) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return max(minimum, int(raw))
    except ValueError:
        return default


class RetentionScheduler:
    """Periodic in-process background scheduler for research data retention enforcement."""

    def __init__(
        self,
        *,
        enabled: bool | None = None,
        interval_seconds: int | None = None,
        dry_run: bool | None = None,
        include_imported_datasets: bool | None = None,
        run_on_startup: bool = False,
    ) -> None:
        self.enabled = _env_bool("QORA_RETENTION_SCHEDULER_ENABLED", False) if enabled is None else enabled
        self.interval_seconds = (
            _env_int("QORA_RETENTION_INTERVAL_SECONDS", 86400, minimum=1)
            if interval_seconds is None
            else max(1, interval_seconds)
        )
        self.dry_run = _env_bool("QORA_RETENTION_DRY_RUN", False) if dry_run is None else dry_run
        self.include_imported_datasets = (
            _env_bool("QORA_RETENTION_INCLUDE_IMPORTED", False)
            if include_imported_datasets is None
            else include_imported_datasets
        )
        self.run_on_startup = run_on_startup
        self._task: asyncio.Task[None] | None = None
        self._stop_event: asyncio.Event | None = None

    def run_once(self) -> None:
        storage = LearnerStorage()
        req = RetentionCleanupRequest(
            dry_run=self.dry_run,
            include_imported_datasets=self.include_imported_datasets,
        )
        record = run_retention_cleanup(storage, req)
        logger.info(
            "Retention cleanup %s finished: status=%s affected_participants=%d affected_records=%d",
            record.cleanup_id,
            record.status,
            record.affected_participants,
            record.affected_records,
        )

    async def _loop(self) -> None:
        assert self._stop_event is not None
        if self.run_on_startup:
            try:
                await asyncio.to_thread(self.run_once)
            except Exception:
                logger.exception("Scheduled retention startup run failed.")
        while not self._stop_event.is_set():
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=float(self.interval_seconds))
                break
            except asyncio.TimeoutError:
                pass
            try:
                await asyncio.to_thread(self.run_once)
            except Exception:
                logger.exception("Scheduled retention periodic run failed.")

    async def start(self) -> None:
        if not self.enabled or self._task is not None:
            return
        self._stop_event = asyncio.Event()
        self._task = asyncio.create_task(self._loop(), name="qora-retention-scheduler")

    async def stop(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        if self._task is not None:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
            self._task = None
            self._stop_event = None
