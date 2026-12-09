import asyncio
import time

from core.config import CATALOG_BACKOFF, CATALOG_MIN_GAP, CATALOG_TTL
from core.quest_info import list_quests, refresh_states


class QuestCache:
    def __init__(self, db):
        self.db = db
        self._mem: dict[int, dict] = {}
        self._locks: dict[int, asyncio.Lock] = {}
        self._dirty: set[int] = set()
        self._last_try: dict[int, float] = {}
        self._last_err: dict[int, str] = {}
        self._block_until: dict[int, float] = {}

    def _lock(self, uid: int) -> asyncio.Lock:
        lk = self._locks.get(uid)
        if lk is None:
            lk = self._locks[uid] = asyncio.Lock()
        return lk

    async def _entry(self, uid: int):
        e = self._mem.get(uid)
        if e is not None:
            return e
        try:
            row = await self.db.get_quest_cache(uid)
        except Exception:
            row = None
        if row:
            e = {"quests": row[0], "ts": row[1]}
            self._mem[uid] = e
            await self._archive(uid, e["quests"])
        return e

    async def _archive(self, uid: int, quests: list):
        try:
            await self.db.archive_completed(uid, quests)
        except Exception:
            pass
        try:
            await self.db.archive_missed(uid, refresh_states(quests))
        except Exception:
            pass

    @staticmethod
    def _pack(e: dict, source: str, error: str | None = None, throttled: bool = False) -> dict:
        return {"ok": True, "quests": refresh_states(e["quests"]), "fetched_at": e["ts"],
                "source": source, "error": error, "throttled": throttled}

    async def peek(self, uid: int):
        e = await self._entry(uid)
        return self._pack(e, "cache") if e else None

    def forget(self, uid: int):
        """Drop everything held in memory for a deleted account."""
        self._mem.pop(uid, None)
        self._locks.pop(uid, None)
        self._dirty.discard(uid)
        self._last_try.pop(uid, None)
        self._last_err.pop(uid, None)
        self._block_until.pop(uid, None)

    def token_replaced(self, uid: int):
        self._last_err.pop(uid, None)
        self._block_until.pop(uid, None)
        self._last_try.pop(uid, None)
        self._dirty.add(uid)

    def mark_dirty(self, uid: int):
        self._dirty.add(uid)

    async def get(self, token: str, uid: int, proxy: str | None = None, force: bool = False,
                   on_stage=None) -> dict:
        def stage(name):
            if on_stage:
                try:
                    on_stage(name)
                except Exception:
                    pass

        async with self._lock(uid):
            now = time.time()
            e = await self._entry(uid)
            blocked = now < self._block_until.get(uid, 0.0)
            too_soon = now - self._last_try.get(uid, 0.0) < CATALOG_MIN_GAP

            if e is not None:
                fresh = (now - e["ts"]) < CATALOG_TTL and uid not in self._dirty
                if fresh and not force:
                    stage("cache")
                    return self._pack(e, "cache")
                if blocked:
                    stage("cache")
                    return self._pack(e, "cache", error="err_429", throttled=True)
                if too_soon:
                    stage("cache")
                    return self._pack(e, "cache", throttled=True)
            else:
                if blocked:
                    return {"ok": False, "key": "err_429"}
                if too_soon and uid in self._last_err:
                    return {"ok": False, "key": self._last_err[uid]}

            self._last_try[uid] = now
            stage("connect")
            res = await asyncio.to_thread(list_quests, token, proxy)

            if res.get("ok"):
                stage("received")
                ts = time.time()
                e = {"quests": res["quests"], "ts": ts}
                self._mem[uid] = e
                self._dirty.discard(uid)
                self._last_err.pop(uid, None)
                stage("saving")
                try:
                    await self.db.set_quest_cache(uid, e["quests"], ts)
                except Exception:
                    pass
                await self._archive(uid, e["quests"])
                return self._pack(e, "network")

            key = res.get("key", "err_unknown")
            self._last_err[uid] = key
            if key == "err_429":
                self._block_until[uid] = time.time() + CATALOG_BACKOFF
            if key == "err_401":
                return {"ok": False, "key": key}
            if e is not None:
                return self._pack(e, "cache", error=key)
            return {"ok": False, "key": key}
