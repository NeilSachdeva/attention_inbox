from __future__ import annotations

import logging
import threading
import time

try:
    from apscheduler.schedulers.asyncio import AsyncIOScheduler
except Exception:  # noqa: BLE001
    class AsyncIOScheduler:  # type: ignore[override]
        def __init__(self, timezone: str = "UTC"):
            self.running = False
            self._jobs: dict[str, dict] = {}
            self._thread: threading.Thread | None = None

        def add_job(self, func, trigger: str, seconds: int, id: str, replace_existing: bool = True):
            if trigger != "interval":
                raise ValueError("Fallback scheduler only supports interval trigger")
            if not replace_existing and id in self._jobs:
                return None
            self._jobs[id] = {
                "func": func,
                "seconds": seconds,
                "next_run": time.monotonic() + seconds,
            }
            return None

        def _run_loop(self):
            while self.running:
                now = time.monotonic()
                for job in list(self._jobs.values()):
                    if now >= job["next_run"]:
                        try:
                            job["func"]()
                        except Exception:  # noqa: BLE001
                            logging.getLogger(__name__).exception("Fallback scheduler job failed")
                        finally:
                            job["next_run"] = time.monotonic() + job["seconds"]
                time.sleep(0.5)

        def start(self):
            if self.running:
                return
            self.running = True
            self._thread = threading.Thread(target=self._run_loop, daemon=True)
            self._thread.start()

        def shutdown(self, wait: bool = False):
            self.running = False
            if wait and self._thread:
                self._thread.join(timeout=2)
            self._thread = None

from app.db import SessionLocal
from app.services.sync import sync_all_accounts
from app.settings import get_settings

logger = logging.getLogger(__name__)

scheduler = AsyncIOScheduler(timezone="UTC")


def _sync_job() -> None:
    with SessionLocal() as db:
        totals = sync_all_accounts(db)
        logger.info("sync_all_accounts totals=%s", totals)


def start_scheduler() -> None:
    if scheduler.running:
        return

    interval = max(30, get_settings().sync_interval_seconds)
    scheduler.add_job(_sync_job, "interval", seconds=interval, id="sync_all_accounts", replace_existing=True)
    scheduler.start()
    # Run one sync immediately so first-time users do not wait for the full interval.
    _sync_job()
    logger.info("scheduler started interval_seconds=%s", interval)


def stop_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("scheduler stopped")
