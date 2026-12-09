"""Run retention scheduling in a standalone worker process."""

from __future__ import annotations

import asyncio
import logging
import signal

from services.api.research.scheduler import RetentionScheduler


async def _run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    scheduler = RetentionScheduler(enabled=True, run_on_startup=False)
    await scheduler.start()
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(signum, stop_event.set)
        except NotImplementedError:
            signal.signal(signum, lambda _signum, _frame: loop.call_soon_threadsafe(stop_event.set))
    try:
        await stop_event.wait()
    finally:
        await scheduler.stop()


def main() -> None:
    asyncio.run(_run())


if __name__ == "__main__":
    main()
