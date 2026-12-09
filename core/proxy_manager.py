"""
Proxy pool manager with sticky per-user assignment.

- Loads proxies from proxies.txt
- Each user has a POOL of proxies (one or many); a proxy can serve many users
  (manual binding). Automatic assignment stays one-proxy-per-user, exclusive.
- Within a pool the current proxy is sticky; on failure the next alive one is used (failover)
- Supports disabling individual proxies
- Health-checks on startup (ignores disabled)
- Uses hashlib.md5 for deterministic assignment across restarts
"""
import asyncio
import hashlib
import json
import time
import logging
from datetime import date as _date
from pathlib import Path
from typing import Optional

from core.config import BASE_DIR


log = logging.getLogger("proxies")

STATE_FILE = BASE_DIR / "proxy_state.json"
FAILURES_FILE = BASE_DIR / "proxy_failures.json"

HEALTH_URL = "https://discord.com/api/v9/gateway"
NET_CHECK_URLS = ("https://www.cloudflare.com/cdn-cgi/trace",
                  "http://connectivitycheck.gstatic.com/generate_204")
HEALTH_OK_STATUS = (200, 429)
HEALTH_CONCURRENCY = 8
HEALTH_ROUNDS = 2
FAIL_STREAK = 3
RUNTIME_COOLDOWN = 300
HEALTH_COOLDOWN = 900

def _norm_pool(v) -> list[str]:
    if isinstance(v, str):
        return [v] if v else []
    if isinstance(v, (list, tuple)):
        return [p for p in dict.fromkeys(v) if isinstance(p, str) and p]
    return []


class ProxyManager:
    def __init__(self, proxy_file: str = "proxies.txt"):
        pf = Path(proxy_file)
        self.proxy_file = pf if pf.is_absolute() else BASE_DIR / pf
        self._proxies: list[str] = []
        self._dead: dict[str, float] = {}
        self._user_assignments: dict[int, list[str]] = {}
        self._current: dict[int, str] = {}
        self._disabled: set[str] = set()
        self._fail_dates: dict[str, list[str]] = {}
        self._streak: dict[str, int] = {}
        self._pinned: set[int] = set()
        self._names: dict[int, str] = {}
        self._load_state()
        self._load_failures()

    # --------------------------------------------------------------
    # State persistence
    # --------------------------------------------------------------
    def _load_state(self):
        if not STATE_FILE.exists():
            return
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            raw = data.get("assignments", {}) or {}
            self._user_assignments = {}
            for k, v in raw.items():
                pool = _norm_pool(v)
                if pool:
                    self._user_assignments[int(k)] = pool
            self._disabled = set(data.get("disabled", []) or [])
            self._pinned = {int(x) for x in (data.get("pinned", []) or [])}
            self._names = {int(k): str(v) for k, v in (data.get("names", {}) or {}).items()}
            log.info(
                f"proxy state loaded: {len(self._user_assignments)} assignments, "
                f"{len(self._disabled)} disabled"
            )
        except Exception as e:
            log.warning(f"failed to load proxy state: {e}")
            self._user_assignments = {}
            self._disabled = set()
            self._pinned = set()
            self._names = {}

    def _save_state(self):
        try:
            data = {
                "assignments": {
                    str(k): list(v) for k, v in self._user_assignments.items()
                },
                "disabled": sorted(self._disabled),
                "pinned": sorted(self._pinned),
                "names": {str(k): v for k, v in self._names.items()},
            }
            STATE_FILE.write_text(
                json.dumps(data, indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception as e:
            log.warning(f"failed to save proxy state: {e}")

        # --------------------------------------------------------------
    # Failure tracking (consecutive daily failures)
    # --------------------------------------------------------------
    def _load_failures(self):
        if not FAILURES_FILE.exists():
            return
        try:
            data = json.loads(FAILURES_FILE.read_text(encoding="utf-8"))
            raw = data.get("failures", {}) or {}
            self._fail_dates = {
                k: list(v) for k, v in raw.items()
                if isinstance(v, list)
            }
            log.info(f"loaded failures for {len(self._fail_dates)} proxies")
        except Exception as e:
            log.warning(f"failed to load failures: {e}")
            self._fail_dates = {}

    def _save_failures(self):
        try:
            FAILURES_FILE.write_text(
                json.dumps({"failures": self._fail_dates},
                           indent=2, ensure_ascii=False),
                encoding="utf-8",
            )
        except Exception as e:
            log.warning(f"failed to save failures: {e}")

    def _record_failure(self, proxy: str):
        today = _date.today().isoformat()
        dates = self._fail_dates.get(proxy, [])
        if today not in dates:
            dates.append(today)
        self._fail_dates[proxy] = dates
        self._save_failures()

    def _record_success(self, proxy: str):
        if proxy in self._fail_dates:
            del self._fail_dates[proxy]
            self._save_failures()


    def _remove_from_file(self, proxy: str) -> bool:
        if not self.proxy_file.exists():
            return False
        try:
            lines = self.proxy_file.read_text(encoding="utf-8").splitlines()
            target = proxy.strip()
            new_lines = [l for l in lines if l.strip() != target]
            if len(new_lines) == len(lines):
                return False
            self.proxy_file.write_text(
                "\n".join(new_lines).rstrip() + "\n",
                encoding="utf-8",
            )
            log.info(f"removed from file: {proxy[:40]}...")
            return True
        except Exception as e:
            log.warning(f"remove_from_file failed: {e}")
            return False


    # --------------------------------------------------------------
    # --------------------------------------------------------------
    def all_proxies(self) -> list[str]:
        return list(self._proxies)

    def add_proxies(self, urls: list[str], sort: bool = True) -> int:
        from core.proxy_parse import _sort_key
        current = list(self._proxies)
        have = set(current)
        added = [u for u in dict.fromkeys(urls) if u not in have]
        if not added:
            return 0
        merged = current + added
        if sort:
            merged.sort(key=_sort_key)
        tmp = self.proxy_file.with_suffix(".tmp")
        tmp.write_text("\n".join(merged) + "\n", encoding="utf-8")
        tmp.replace(self.proxy_file)
        self.load()
        return len(added)

    def remove_proxy(self, proxy: str) -> bool:
        ok = self._remove_from_file(proxy)
        if ok:
            self._fail_dates.pop(proxy, None)
            self._dead.pop(proxy, None)
            self.load()
        return ok

    # --------------------------------------------------------------
    # Loading
    # --------------------------------------------------------------
    def load(self) -> int:
        if not self.proxy_file.exists():
            log.warning(
                f"proxy file {self.proxy_file} not found — running without proxies"
            )
            self._proxies = []
            return 0

        lines = self.proxy_file.read_text(encoding="utf-8").splitlines()
        self._proxies = [
            l.strip()
            for l in lines
            if l.strip() and not l.strip().startswith("#")
        ]

        # prune assignments/disabled for proxies no longer in file
        valid = set(self._proxies)
        cleaned = {}
        for u, pool in self._user_assignments.items():
            kept = [p for p in pool if p in valid]
            if kept:
                cleaned[u] = kept
        if cleaned != self._user_assignments:
            self._current = {u: p for u, p in self._current.items() if p in valid}
            self._user_assignments = cleaned
            self._save_state()
        stale = {u for u in self._pinned if u not in self._user_assignments}
        if stale:
            self._pinned -= stale
            self._save_state()
        new_disabled = {p for p in self._disabled if p in valid}
        if new_disabled != self._disabled:
            self._disabled = new_disabled
            self._save_state()

        log.info(f"loaded {len(self._proxies)} proxies")
        return len(self._proxies)

    @property
    def enabled(self) -> bool:
        return len(self._proxies) > 0

    # --------------------------------------------------------------
    # Health
    # --------------------------------------------------------------
    def is_alive(self, proxy: str) -> bool:
        return time.time() >= self._dead.get(proxy, 0.0)

    def alive_proxies(self) -> list[str]:
        return [
            p for p in self._proxies
            if self.is_alive(p) and p not in self._disabled
        ]

    def mark_failed(self, proxy: str, cooldown: int = RUNTIME_COOLDOWN, force: bool = False):
        n = self._streak.get(proxy, 0) + 1
        self._streak[proxy] = n
        if not force and n < FAIL_STREAK:
            return
        self._dead[proxy] = time.time() + cooldown
        log.warning(f"proxy marked dead for {cooldown}s: {proxy[:40]}...")

    def mark_success(self, proxy: str):
        self._streak.pop(proxy, None)
        if proxy in self._dead:
            del self._dead[proxy]

    # --------------------------------------------------------------
    # Assignment
    # --------------------------------------------------------------
    def _usable(self, proxy: str) -> bool:
        return proxy in self._proxies and proxy not in self._disabled and self.is_alive(proxy)

    def _used_proxies(self) -> set[str]:
        return {p for pool in self._user_assignments.values() for p in pool}

    def _free_proxies(self) -> list[str]:
        """Free = not in any user's pool, not disabled, alive."""
        used = self._used_proxies()
        return [
            p for p in self._proxies
            if p not in used
            and p not in self._disabled
            and self.is_alive(p)
        ]

    def _pick(self, user_id: int) -> Optional[str]:
        pool = self._user_assignments.get(user_id)
        if not pool:
            return None
        cur = self._current.get(user_id)
        if cur in pool and self._usable(cur):
            return cur
        ordered = pool
        if cur in pool:
            i = pool.index(cur)
            ordered = pool[i + 1:] + pool[:i + 1]
        for p in ordered:
            if self._usable(p):
                self._current[user_id] = p
                return p
        return None

    def auto_assign(self, user_id: int) -> tuple[Optional[str], str]:
        """
        Assign a proxy to a user.
        Returns (proxy, reason):
          (proxy, '')                 → newly assigned
          (proxy, 'already_assigned') → user already had a live proxy
          (None,  'no_proxies')       → no proxies in file
          (None,  'all_taken')        → all proxies used or disabled
        """
        if not self._proxies:
            return None, "no_proxies"

        existing = self._user_assignments.get(user_id) or []
        if existing and user_id in self._pinned:
            return existing[0], "already_assigned"
        if existing:
            live = [p for p in existing if self._usable(p)]
            if live:
                if live != existing:
                    self._user_assignments[user_id] = live
                    self._save_state()
                return live[0], "already_assigned"
            log.warning(f"user {user_id}: releasing dead proxy")
            del self._user_assignments[user_id]
            self._current.pop(user_id, None)
            self._save_state()

        free = self._free_proxies()
        if not free:
            return None, "all_taken"

        # Deterministic pick (stable across restarts)
        idx = int(
            hashlib.md5(str(user_id).encode()).hexdigest(), 16
        ) % len(free)
        proxy = free[idx]
        self._user_assignments[user_id] = [proxy]
        self._current[user_id] = proxy
        self._save_state()
        return proxy, ""

    def release_user(self, user_id: int) -> bool:
        """Free the proxies held by a user (used when the account is deleted)."""
        gone = self._user_assignments.pop(user_id, None)
        self._pinned.discard(user_id)
        self._names.pop(user_id, None)
        self._current.pop(user_id, None)
        if gone is None:
            return False
        self._save_state()
        return True

    def prune_orphans(self, valid_uids) -> int:
        valid = {int(u) for u in valid_uids}
        ghosts = [u for u in set(self._user_assignments) | self._pinned | set(self._names)
                  if u not in valid]
        for u in ghosts:
            self._user_assignments.pop(u, None)
            self._pinned.discard(u)
            self._names.pop(u, None)
            self._current.pop(u, None)
        if ghosts:
            self._save_state()
            log.info(f"released proxies of {len(ghosts)} orphan accounts")
        return len(ghosts)

    def is_pinned(self, user_id: int) -> bool:
        return user_id in self._pinned and user_id in self._user_assignments

    def owner_name(self, user_id: int) -> str:
        return self._names.get(user_id, "")

    def bind_users(self, user_ids: list[int], proxies: list[str],
                   names: dict[int, str] | None = None, replace: bool = False) -> dict:
        px = [p for p in dict.fromkeys(proxies) if p in self._proxies]
        uids = list(dict.fromkeys(int(u) for u in user_ids))
        if not px or not uids:
            return {"users": 0, "proxies": 0}
        for p in px:
            self._disabled.discard(p)
            self._dead.pop(p, None)
            self._streak.pop(p, None)
        taking = set(px)
        for ou, pool in list(self._user_assignments.items()):
            if ou in uids or ou in self._pinned:
                continue
            left = [p for p in pool if p not in taking]
            if len(left) != len(pool):
                if left:
                    self._user_assignments[ou] = left
                else:
                    self._user_assignments.pop(ou, None)
                self._current.pop(ou, None)
        for uid in uids:
            keep = list(self._user_assignments.get(uid, [])) \
                if (uid in self._pinned and not replace) else []
            self._user_assignments[uid] = list(dict.fromkeys(keep + px))
            self._pinned.add(uid)
            self._current.pop(uid, None)
            nm = (names or {}).get(uid)
            if nm:
                self._names[uid] = nm
        self._save_state()
        return {"users": len(uids), "proxies": len(px)}

    def bind_user(self, user_id: int, proxy: str, name: str = "") -> tuple[bool, str]:
        if proxy not in self._proxies:
            return False, "not_found"
        self.bind_users([user_id], [proxy], {user_id: name} if name else None)
        return True, ""

    def bind_all_to_user(self, user_id: int, name: str = "") -> int:
        px = [p for p in self._proxies if p not in self._disabled]
        r = self.bind_users([user_id], px, {user_id: name} if name else None, replace=True)
        return r["proxies"]

    def assign_one_to_one(self, user_ids: list[int], proxies: list[str] | None = None,
                          names: dict[int, str] | None = None) -> int:
        pool = [p for p in (proxies if proxies is not None else self._proxies)
                if p in self._proxies and (proxies is not None or p not in self._disabled)]
        pool = list(dict.fromkeys(pool))
        n = min(len(user_ids), len(pool))
        for i in range(n):
            uid = int(user_ids[i])
            self.bind_users([uid], [pool[i]], names, replace=True)
        return n

    def unbind_user(self, user_id: int, proxy: str | None = None) -> bool:
        pool = self._user_assignments.get(user_id)
        if pool is None and user_id not in self._pinned:
            return False
        if proxy is not None and pool and proxy in pool:
            pool = [p for p in pool if p != proxy]
            if pool:
                self._user_assignments[user_id] = pool
                if self._current.get(user_id) == proxy:
                    self._current.pop(user_id, None)
                self._save_state()
                return True
        self._pinned.discard(user_id)
        self._user_assignments.pop(user_id, None)
        self._names.pop(user_id, None)
        self._current.pop(user_id, None)
        self._save_state()
        return True

    def unbind_proxy(self, proxy: str) -> int:
        users = self.users_with_proxy(proxy)
        for u in users:
            self.unbind_user(u, proxy)
        return len(users)

    def get_pool(self, user_id: int) -> list[str]:
        return list(self._user_assignments.get(user_id, []))

    def get_assignment(self, user_id: int) -> Optional[str]:
        pool = self._user_assignments.get(user_id)
        if not pool:
            return None
        return self._pick(user_id) or pool[0]

    def describe_user(self, user_id: int) -> str:
        pool = self._user_assignments.get(user_id)
        if not pool:
            return ""
        cur = self.get_assignment(user_id)
        label = f"#{self.index_of_proxy(cur) or '?'}"
        return f"{label} +{len(pool) - 1}" if len(pool) > 1 else label

    def users_with_proxy(self, proxy: str) -> list[int]:
        return [u for u, pool in self._user_assignments.items() if proxy in pool]

    def alternate(self, proxy: str) -> Optional[str]:
        cands: list[str] = []
        for pool in self._user_assignments.values():
            if proxy in pool:
                cands += [p for p in pool if p != proxy and self._usable(p)]
        cands = list(dict.fromkeys(cands))
        if not cands:
            return None
        alt = cands[0]
        for u, pool in self._user_assignments.items():
            if proxy in pool and alt in pool and self._current.get(u) in (proxy, None):
                self._current[u] = alt
        return alt

    # Compatibility alias used by quest_worker / older code paths
    def get_for_user(self, user_id: int) -> Optional[str]:
        """Return the user's current proxy (sticky within the pool). Fails over to the next
        alive one; auto-reassigns (unpinned users only) if the whole pool is dead."""
        pool = self._user_assignments.get(user_id)
        if not pool:
            return None
        pick = self._pick(user_id)
        if pick:
            return pick
        if user_id in self._pinned:
            return pool[0]
        log.warning(f"user {user_id}: releasing dead proxy {pool[0][:40]}")
        new_proxy, reason = self.auto_assign(user_id)
        if new_proxy:
            log.info(f"user {user_id}: reassigned → {new_proxy[:40]}")
        else:
            log.warning(f"user {user_id}: no proxy available ({reason})")
        return new_proxy

    # --------------------------------------------------------------
    # Disable / enable
    # --------------------------------------------------------------
    def disable_proxy(self, proxy: str, reason: str = ""):
        self._disabled.add(proxy)
        self._save_state()
        if reason:
            log.warning(f"proxy disabled: {proxy[:40]}... reason: {reason}")

    def enable_proxy(self, proxy: str):
        if proxy in self._disabled:
            self._disabled.discard(proxy)
            self._save_state()


    def disabled_proxies(self) -> list[str]:
        return [p for p in self._proxies if p in self._disabled]


    def index_of_proxy(self, proxy: str) -> Optional[int]:
        try:
            return self._proxies.index(proxy) + 1
        except ValueError:
            return None

    # --------------------------------------------------------------
    # Stats
    # --------------------------------------------------------------
    def stats(self) -> dict:
        total = len(self._proxies)
        disabled = len(self._disabled)
        alive = len(self.alive_proxies())
        dead = sum(1 for p in self._proxies
                   if p not in self._disabled and not self.is_alive(p))
        assigned_users = len(self._user_assignments)
        free = len(self._free_proxies())
        return {
            "total": total,
            "alive": alive,
            "dead": dead,
            "disabled": disabled,
            "assigned_users": assigned_users,
            "free": free,
            "free_alive": free,
        }

    # --------------------------------------------------------------
    # Health check (ignores disabled proxies)
    # --------------------------------------------------------------
    @staticmethod
    async def _internet_ok(aiohttp) -> bool:
        for _ in range(2):
            for url in (HEALTH_URL,) + NET_CHECK_URLS:
                try:
                    async with aiohttp.ClientSession(
                            timeout=aiohttp.ClientTimeout(total=8), trust_env=True) as sess:
                        async with sess.get(url) as r:
                            if r.status < 500:
                                return True
                except Exception:
                    pass
            await asyncio.sleep(1.0)
        return False

    @staticmethod
    async def _probe_once(aiohttp, proxy: str, timeout: float) -> bool:
        try:
            async with aiohttp.ClientSession(
                    timeout=aiohttp.ClientTimeout(total=timeout)) as sess:
                async with sess.get(HEALTH_URL, proxy=proxy) as r:
                    return r.status in HEALTH_OK_STATUS
        except Exception:
            return False

    async def _probe_many(self, targets: list[str], timeout: float = 10.0):
        import aiohttp
        if not await self._internet_ok(aiohttp):
            return [], [], True
        sem = asyncio.Semaphore(HEALTH_CONCURRENCY)

        async def one(p: str):
            for n in range(HEALTH_ROUNDS):
                async with sem:
                    if await self._probe_once(aiohttp, p, timeout):
                        return p, True
                if n < HEALTH_ROUNDS - 1:
                    await asyncio.sleep(1.5)
            return p, False

        res = await asyncio.gather(*[one(p) for p in targets], return_exceptions=True)
        ok, fail = [], []
        for p, r in zip(targets, res):
            (ok if (not isinstance(r, BaseException) and r[1]) else fail).append(p)
        return ok, fail, False

    async def health_check(self, timeout: int = 10) -> dict:

        targets = [p for p in self._proxies if p not in self._disabled]
        if not targets:
            return {"ok": 0, "fail": 0}
        ok, fail, offline = await self._probe_many(targets, max(float(timeout), 10.0))
        if offline:
            return {"ok": 0, "fail": 0, "offline": True}

        for p in ok:
            self.mark_success(p)
        for p in fail:
            self.mark_failed(p, cooldown=HEALTH_COOLDOWN, force=True)
        log.info(f"proxy health: {len(ok)} ok, {len(fail)} fail")
        return {"ok": len(ok), "fail": len(fail)}

    async def prune_dead_now(self) -> dict:

        result = {
            "tested": 0, "ok": 0, "fail": 0,
            "removed": [], "reassigned": 0,
            "orphaned_users": [], "offline": False, "kept": 0,
        }
        targets = [p for p in self._proxies if p not in self._disabled]
        if not targets:
            return result
        result["tested"] = len(targets)

        ok_list, fail_list, offline = await self._probe_many(targets, 12.0)
        if offline:
            result["offline"] = True
            return result
        result["ok"], result["fail"] = len(ok_list), len(fail_list)

        for p in ok_list:
            self._record_success(p)
            self.mark_success(p)
        for p in fail_list:
            self._record_failure(p)
            self.mark_failed(p, cooldown=HEALTH_COOLDOWN, force=True)

        pinned_proxies = {p for u in self._pinned for p in self._user_assignments.get(u, [])}
        all_failed = bool(targets) and not ok_list
        to_remove = [] if all_failed else [p for p in fail_list if p not in pinned_proxies]
        result["kept"] = len(fail_list) - len(to_remove)

        affected_users: set[int] = set()
        for p in to_remove:
            affected_users.update(self.users_with_proxy(p))

        for p in to_remove:
            self._remove_from_file(p)
            self._fail_dates.pop(p, None)
        self._save_failures()

        if to_remove:
            self.load()
            result["removed"] = to_remove

        for uid in sorted(affected_users):
            if self._user_assignments.get(uid):
                self._current.pop(uid, None)
                continue
            free = self._free_proxies()
            if not free:
                result["orphaned_users"].append(uid)
                continue
            idx = int(hashlib.md5(f"{uid}".encode()).hexdigest(), 16) % len(free)
            self._user_assignments[uid] = [free[idx]]
            self._current.pop(uid, None)
            result["reassigned"] += 1

        self._save_state()
        result["orphaned_users"] = sorted(set(result["orphaned_users"]))
        return result


# Global singleton
proxy_manager = ProxyManager()