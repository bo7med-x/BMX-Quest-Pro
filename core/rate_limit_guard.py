# rate_limit_guard.py
"""
Global Rate Limit Guard — circuit breaker per (token, bucket).
"""
import hashlib
import threading
import time


class GlobalRateLimitGuard:
    def __init__(self):
        self._until: dict[str, float] = {}
        self._lock = threading.Lock()

    @staticmethod
    def bucket_of(url: str) -> str:
        if "/quests/" in url:
            if url.endswith("/heartbeat"):
                return "quests:heartbeat"
            if url.endswith("/enroll"):
                return "quests:enroll"
            if url.endswith("/video-progress"):
                return "quests:video-progress"
            if "/quests/@me" in url:
                return "quests:me"
            return "quests:generic"
        if "/channels/" in url and "/messages/" in url:
            return "channels:messages"
        return "default"

    def key_for(self, token: str, url: str) -> str:
        h = hashlib.sha256(token.encode()).hexdigest()[:16]
        return f"{h}:{self.bucket_of(url)}"

    def wait_sync(self, key: str, max_wait: float = 90.0, abort_cb=None) -> bool:
        while True:
            if abort_cb and abort_cb():
                return True
            with self._lock:
                delta = self._until.get(key, 0) - time.time()
            if delta <= 0:
                return False
            time.sleep(min(delta, max_wait, 0.2))

    def longest_wait(self, token: str) -> float:
        prefix = hashlib.sha256(token.encode()).hexdigest()[:16] + ":"
        with self._lock:
            return max([u - time.time() for k, u in self._until.items()
                        if k.startswith(prefix)], default=0.0)

    def active_waits(self, token: str) -> dict:
        """{bucket: seconds left} for every bucket of this token still cooling down."""
        prefix = hashlib.sha256(token.encode()).hexdigest()[:16] + ":"
        now = time.time()
        with self._lock:
            return {k[len(prefix):]: u - now for k, u in self._until.items()
                    if k.startswith(prefix) and u > now}

    def trip(self, key: str, retry_after: float):
        with self._lock:
            new_until = time.time() + retry_after
            if new_until > self._until.get(key, 0):
                self._until[key] = new_until


guard = GlobalRateLimitGuard()