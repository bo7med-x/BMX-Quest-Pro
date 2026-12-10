"""
Anti-ban safety layer.

* Quest pacing: a mandatory cooldown between starting quests plus a minimum
  spacing between quest completions (the closest thing to "claiming" in this
  app - progress is pushed until Discord marks the quest complete).
* Orbs hoarding threshold used by the pre-flight balance check.

State is process-wide and thread-safe: the video runner lives on a worker
thread while the play/achievement runners are asyncio coroutines.
"""
from __future__ import annotations

import hashlib
import threading
import time

# ───────────── Defaults ─────────────
QUEST_START_DELAY = 60          # seconds between starting two quests
COMPLETION_SPACING = 300        # min seconds between two quest completions
ORBS_WARN_THRESHOLD = 20_000    # balance at/above which we warn the user

META_KEY = "safety_delays"      # "1" = enforced (default), "0" = user bypassed


class _SafetyState:
    def __init__(self):
        self._lock = threading.Lock()
        self._enforced = True
        self._spacing = COMPLETION_SPACING
        self._last_start: dict[str, float] = {}
        self._last_done: dict[str, float] = {}

    # ---- on/off switch ----
    @property
    def enforced(self) -> bool:
        with self._lock:
            return self._enforced

    def set_enforced(self, on: bool) -> None:
        with self._lock:
            self._enforced = bool(on)

    def set_spacing_minutes(self, minutes: int) -> None:
        with self._lock:
            self._spacing = max(1, min(5, int(minutes))) * 60

    # ---- pacing bookkeeping (per account token) ----
    @staticmethod
    def _key(token: str) -> str:
        return hashlib.sha256((token or "").encode()).hexdigest()[:16]

    def mark_start(self, token: str) -> None:
        with self._lock:
            self._last_start[self._key(token)] = time.time()

    def mark_done(self, token: str) -> None:
        with self._lock:
            self._last_done[self._key(token)] = time.time()

    def wait_needed(self, token: str) -> float:
        """Seconds the caller must still wait before starting the next quest."""
        with self._lock:
            if not self._enforced:
                return 0.0
            k = self._key(token)
            now = time.time()
            need = 0.0
            ls = self._last_start.get(k)
            if ls is not None:
                need = max(need, ls + QUEST_START_DELAY - now)
            ld = self._last_done.get(k)
            if ld is not None:
                need = max(need, ld + self._spacing - now)
            return max(0.0, need)


safety = _SafetyState()


def fmt_wait(seconds: float) -> str:
    s = max(0, int(round(seconds)))
    return f"{s // 60}:{s % 60:02d}"


def is_hoarding(balance) -> bool:
    try:
        return int(balance) >= ORBS_WARN_THRESHOLD
    except (TypeError, ValueError):
        return False
