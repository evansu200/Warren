"""Rate-limit-aware, resumable fetch queue.

Status per ticker lives in SQLite, so a run interrupted halfway resumes where it left off, and the
cache TTLs mean fresh tickers are skipped entirely. The UI runs the same loop in a background thread.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from warren.data.hub import DataHub

log = logging.getLogger(__name__)

ProgressFn = Callable[[str, str, str, int, int], None]


@dataclass
class QueueResult:
    fetched: list[str] = field(default_factory=list)
    skipped_fresh: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    deferred: list[str] = field(default_factory=list)


def plan(hub: DataHub, tickers: list[str], max_fetch: int | None) -> tuple[list[str], list[str], list[str]]:
    """Split tickers into (to_fetch_now, fresh, deferred_to_next_run). Previously-failed tickers go last."""
    status = hub.cache.queue_status(tickers)
    stale = [t for t in tickers if hub.needs_fetch(t)]
    fresh = [t for t in tickers if t not in set(stale)]
    stale.sort(key=lambda t: (status[t]["status"] == "failed", status[t]["attempts"]))
    if max_fetch is not None and len(stale) > max_fetch:
        return stale[:max_fetch], fresh, stale[max_fetch:]
    return stale, fresh, []


def run_queue(
    hub: DataHub,
    tickers: list[str],
    max_fetch: int | None = None,
    force: bool = False,
    stop_event: threading.Event | None = None,
    on_progress: ProgressFn | None = None,
) -> QueueResult:
    res = QueueResult()
    if force:
        todo, fresh, deferred = list(tickers), [], []
        if max_fetch is not None:
            todo, deferred = todo[:max_fetch], todo[max_fetch:]
    else:
        todo, fresh, deferred = plan(hub, tickers, max_fetch)
    res.skipped_fresh, res.deferred = fresh, deferred
    for t in fresh:
        if hub.cache.queue_status([t])[t]["status"] != "done":
            hub.cache.queue_set(t, "done", "fresh in cache")
    for t in deferred:
        hub.cache.queue_set(t, "pending", "deferred to a later run (free-tier pacing)")
    for t in todo:
        hub.cache.queue_set(t, "pending", "queued")

    total = len(todo)
    for i, t in enumerate(todo, 1):
        if stop_event is not None and stop_event.is_set():
            res.deferred.extend(todo[i - 1:])
            for rest in todo[i - 1:]:
                hub.cache.queue_set(rest, "pending", "paused")
            break
        hub.cache.queue_set(t, "fetching", "fetching...", bump_attempt=True)
        if on_progress:
            on_progress(t, "fetching", "", i - 1, total)
        status, detail = hub.fetch_ticker(t, force=force)
        hub.cache.queue_set(t, status, detail)
        if status in ("done", "partial"):
            res.fetched.append(t)
        else:
            res.failed[t] = detail
        log.info("[%d/%d] %s -> %s %s", i, total, t, status, "" if detail == "ok" else f"({detail[:160]})")
        if on_progress:
            on_progress(t, status, detail, i, total)
    return res


class BackgroundFetcher:
    """Single background thread per process (the UI holds one via st.cache_resource)."""

    def __init__(self, hub: DataHub):
        self.hub = hub
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self.current: str | None = None
        self.done_count = 0
        self.total = 0
        self.started_at: float | None = None
        self.finished_at: float | None = None
        self.last_error: str | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, tickers: list[str], force: bool = False, max_fetch: int | None = None) -> bool:
        if self.running:
            return False
        self._stop.clear()
        self.done_count, self.total, self.current = 0, 0, None
        self.started_at, self.finished_at, self.last_error = time.time(), None, None

        def progress(t: str, status: str, detail: str, i: int, total: int) -> None:
            self.current = t if status == "fetching" else None
            self.done_count, self.total = i, total

        def work() -> None:
            try:
                run_queue(self.hub, tickers, max_fetch=max_fetch, force=force, stop_event=self._stop, on_progress=progress)
            except Exception as exc:  # pragma: no cover - surfaced in the UI
                log.exception("Background fetch crashed")
                self.last_error = str(exc)
            finally:
                self.current = None
                self.finished_at = time.time()

        self._thread = threading.Thread(target=work, name="warren-fetcher", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
