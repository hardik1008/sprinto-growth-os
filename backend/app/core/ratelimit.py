"""Per-session rate limits for state-changing API calls.

Two fixed one-minute windows: every write, and a smaller budget for calls that spend money or reach outside
(research, drafting, sending, syncing, provider tests). Counters live in Redis so every API process shares them;
if Redis is down the limiter falls back to per-process counters rather than failing requests open or closed.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from collections import defaultdict
from threading import Lock

log = logging.getLogger("sgos.ratelimit")

EXPENSIVE = re.compile(
    r"/(research|drafts|send|sync|regenerate|propose-times|meetings|test|recompute|flush|discover|find-email|verify)"
    r"(/|$)")


class RateLimiter:
    def __init__(self) -> None:
        self.limits: dict[str, int] = {"write": 0, "expensive": 0}  # 0 = off; set from settings at startup
        self._redis = None
        self._redis_url: str | None = None
        self._redis_down_until = 0.0
        self._local: dict[str, int] = defaultdict(int)
        self._lock = Lock()

    def configure(self, write: int, expensive: int, redis_url: str | None) -> None:
        self.limits = {"write": write, "expensive": expensive}
        self._redis_url = redis_url

    def _client(self):
        if self._redis_url is None or time.monotonic() < self._redis_down_until:
            return None
        if self._redis is None:
            import redis

            self._redis = redis.Redis.from_url(self._redis_url, socket_timeout=0.25, socket_connect_timeout=0.25)
        return self._redis

    def _incr(self, key: str) -> int:
        client = self._client()
        if client is not None:
            try:
                pipe = client.pipeline()
                pipe.incr(key)
                pipe.expire(key, 90)
                return int(pipe.execute()[0])
            except Exception as exc:  # noqa: BLE001
                log.warning("rate limiter: Redis unavailable, using local counters", extra={"context": {"error": str(exc)}})
                self._redis_down_until = time.monotonic() + 30
        with self._lock:
            if len(self._local) > 50_000:
                self._local.clear()
            self._local[key] += 1
            return self._local[key]

    def hit(self, identity: str, path: str) -> tuple[bool, int]:
        """Returns (allowed, seconds until the window resets)."""
        window = int(time.time() // 60)
        retry = 60 - int(time.time() % 60)
        buckets = ["write"] + (["expensive"] if EXPENSIVE.search(path) else [])
        for b in buckets:
            limit = self.limits.get(b, 0)
            if limit and self._incr(f"sgos:rl:{b}:{identity}:{window}") > limit:
                return False, retry
        return True, retry

    def reset(self) -> None:
        with self._lock:
            self._local.clear()


def identity(session_cookie: str | None, client_ip: str | None) -> str:
    if session_cookie:
        return "s:" + hashlib.sha256(session_cookie.encode()).hexdigest()[:24]
    return "ip:" + (client_ip or "unknown")


limiter = RateLimiter()
