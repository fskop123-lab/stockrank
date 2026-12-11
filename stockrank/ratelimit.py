"""Throttling, exponential backoff and a persistent daily budget for FMP."""
from __future__ import annotations

import logging
import random
import threading
import time
from contextlib import closing
from datetime import datetime, timezone
from typing import Callable, TypeVar

import requests

from . import db

log = logging.getLogger(__name__)
T = TypeVar("T")


class RateLimited(Exception):
    """The remote API said 'too many requests'."""


class BudgetExhausted(Exception):
    """A daily request budget is used up."""


class Throttle:
    """Keeps at least `min_interval` seconds between calls. Thread-safe."""

    def __init__(self, min_interval: float, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self.min_interval = min_interval
        self._clock = clock
        self._sleep = sleep
        self._next = 0.0
        self._lock = threading.Lock()

    @classmethod
    def per_minute(cls, calls: int, **kw) -> "Throttle":
        return cls(60.0 / calls, **kw)

    def wait(self) -> None:
        with self._lock:
            now = self._clock()
            if now < self._next:
                self._sleep(self._next - now)
                now = self._next
            self._next = now + self.min_interval


def is_rate_limit(exc: BaseException) -> bool:
    if isinstance(exc, RateLimited):
        return True
    name = type(exc).__name__
    if name == "YFRateLimitError":
        return True
    if isinstance(exc, requests.HTTPError) and exc.response is not None and exc.response.status_code == 429:
        return True
    text = str(exc).lower()
    return "too many requests" in text or "rate limit" in text or " 429" in text


def is_transient(exc: BaseException) -> bool:
    if is_rate_limit(exc):
        return True
    if isinstance(exc, (requests.ConnectionError, requests.Timeout)):
        return True
    if isinstance(exc, requests.HTTPError) and exc.response is not None and exc.response.status_code >= 500:
        return True
    text = str(exc).lower()
    return any(s in text for s in ("timed out", "connection reset", "temporarily unavailable", "curl: (28)"))


def with_backoff(fn: Callable[[], T], *, retries: int = 5, base: float = 2.0, cap: float = 120.0,
                 sleep: Callable[[float], None] = time.sleep, label: str = "") -> T:
    """Call fn; on rate limits or transient network errors retry after base*2^n seconds (+ jitter)."""
    attempt = 0
    while True:
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - we re-raise anything we don't handle
            if not is_transient(exc) or attempt >= retries:
                raise
            delay = min(cap, base * (2 ** attempt)) * (1 + random.random() * 0.25)
            kind = "rate limited" if is_rate_limit(exc) else "transient error"
            log.warning("%s %s, retry %d/%d in %.1fs: %s", label, kind, attempt + 1, retries, delay, exc)
            sleep(delay)
            attempt += 1


class DailyBudget:
    """A request budget stored in SQLite, so it survives restarts and is shared by processes.

    The day is the UTC calendar day. `limit` is the provider's limit and `safety` the number of
    calls we never use, so a clock difference with the provider can't push us over.
    """

    def __init__(self, api: str, limit: int, safety: int = 0, db_path=None,
                 today: Callable[[], str] | None = None):
        self.api = api
        self.cap = max(0, limit - safety)
        self.db_path = db_path
        self._today = today or (lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d"))
        self._lock = threading.Lock()

    def used(self) -> int:
        with closing(db.connect(self.db_path)) as conn:
            return db.api_calls_today(conn, self.api, self._today())

    def remaining(self) -> int:
        return max(0, self.cap - self.used())

    def try_consume(self, n: int = 1) -> bool:
        with self._lock, closing(db.connect(self.db_path)) as conn:
            day = self._today()
            if db.api_calls_today(conn, self.api, day) + n > self.cap:
                return False
            db.add_api_call(conn, self.api, day, n)
            return True
