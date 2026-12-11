"""Polite HTTP: per-host rate limiting, timeouts, retries with exponential backoff + jitter."""

from __future__ import annotations

import logging
import random
import threading
import time
from typing import Any

import requests

log = logging.getLogger(__name__)

RETRY_STATUS = {429, 500, 502, 503, 504}


class FetchError(RuntimeError):
    """Raised when a fetch ultimately fails. Callers handle it per ticker."""


class RateLimiter:
    """Minimum-interval limiter (thread-safe). `per_second=8` -> at most ~8 requests/second."""

    def __init__(self, per_second: float | None = None, per_minute: float | None = None):
        rate = per_second if per_second else (per_minute or 60) / 60.0
        self.min_interval = 1.0 / max(rate, 1e-6)
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self) -> None:
        with self._lock:
            now = time.monotonic()
            sleep_for = self._next - now
            self._next = max(now, self._next) + self.min_interval
        if sleep_for > 0:
            time.sleep(sleep_for)


_session_local = threading.local()


def _session() -> requests.Session:
    s = getattr(_session_local, "session", None)
    if s is None:
        s = requests.Session()
        _session_local.session = s
    return s


def request(
    method: str,
    url: str,
    *,
    limiter: RateLimiter | None = None,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    json_body: Any = None,
    timeout: float = 25,
    retries: int = 4,
    backoff: float = 1.5,
    label: str = "",
) -> requests.Response:
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        if limiter:
            limiter.wait()
        try:
            resp = _session().request(method, url, params=params, headers=headers, json=json_body, timeout=timeout)
            if resp.status_code in RETRY_STATUS:
                raise FetchError(f"HTTP {resp.status_code}")
            if resp.status_code >= 400:
                # 4xx other than 429 won't fix itself; don't retry.
                raise FetchError(f"HTTP {resp.status_code} (not retrying)")
            return resp
        except (requests.RequestException, FetchError) as exc:
            last_err = exc
            if "not retrying" in str(exc) or attempt == retries:
                break
            delay = backoff * (2**attempt) + random.uniform(0, 0.5)
            log.warning("%s attempt %d failed (%s); retrying in %.1fs", label or url.split("?")[0], attempt + 1, exc, delay)
            time.sleep(delay)
    raise FetchError(f"{label or url.split('?')[0]}: {last_err}")


def get_json(url: str, **kw: Any) -> Any:
    resp = request("GET", url, **kw)
    try:
        return resp.json()
    except ValueError as exc:
        raise FetchError(f"{kw.get('label') or url}: invalid JSON") from exc


def get_text(url: str, **kw: Any) -> str:
    return request("GET", url, **kw).text
