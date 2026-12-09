"""Resumable multi-connection HTTP downloader.

Features:
  - N parallel connections, each pulling small blocks (HTTP Range) from a shared queue,
    so fast connections naturally take more work.
  - Resume: completed blocks are tracked in a small JSON state file next to the .part file,
    so a restart (or a later retry) continues instead of starting over.
  - Pause / resume / cancel that react within a fraction of a second.
  - Auto reconnect: on network loss (retries forever with backoff until cancelled), on a
    stalled transfer (no bytes for STALL_SECS), and on a sustained speed collapse.
  - Expired signed URLs are re-resolved automatically.
  - Falls back to a single plain stream when the server does not support Range.
"""
from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable

import requests

BLOCK = 1024 * 1024
CHUNK = 128 * 1024
MAX_CONNS = 12
CONNECT_TIMEOUT = 10
READ_TIMEOUT = 12
STALL_SECS = 12.0              # no bytes at all for this long -> reconnect
NO_DATA_NOTICE = 4.0           # no bytes for this long -> UI shows "reconnecting"
SLOW_RATIO = 0.25              # speed below this fraction of the recent peak ...
SLOW_WINDOW = 10.0             # ... for this long -> reconnect
SLOW_MIN_PEAK = 120 * 1024     # ignore slow detection when the peak itself is tiny
RECONNECT_COOLDOWN = 25.0
MAX_AUTH_FAILS = 8
STATE_SAVE_EVERY = 2.0


class DownloadError(Exception):
    """code: cancelled | network | http | rate | io | unknown"""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(code if not detail else f"{code}: {detail}")
        self.code = code


class _Abort(Exception):
    pass


class _Retry(Exception):
    pass


class Control:
    """Thread-safe handle the UI holds. Works before and after the downloader is attached."""

    def __init__(self):
        self._lock = threading.Lock()
        self._dl: "Downloader | None" = None
        self.cancelled = False
        self.paused = False

    def attach(self, dl: "Downloader") -> None:
        with self._lock:
            self._dl = dl
            if self.cancelled:
                dl.cancel()
            elif self.paused:
                dl.pause()

    def pause(self) -> None:
        with self._lock:
            self.paused = True
            if self._dl:
                self._dl.pause()

    def resume(self) -> None:
        with self._lock:
            self.paused = False
            if self._dl:
                self._dl.resume()

    def cancel(self) -> None:
        with self._lock:
            self.cancelled = True
            if self._dl:
                self._dl.cancel()


class Downloader:
    def __init__(self, url: str, part: Path, key: str, headers: dict,
                 on_progress: Callable[[int, int], None] = lambda d, t: None,
                 on_stats: Callable[[dict], None] = lambda s: None,
                 conns: int = MAX_CONNS):
        self._src = url
        self._url = url
        self._part = Path(part)
        self._state_path = Path(str(part) + ".json")
        self._key = key
        self._headers = dict(headers)
        self._headers["Accept"] = "application/octet-stream"
        self._headers["Accept-Encoding"] = "identity"
        self._on_progress = on_progress
        self._on_stats = on_stats
        self._conns = max(1, conns)

        self._lock = threading.Lock()
        self._url_lock = threading.Lock()
        self._url_t = 0.0
        self._cancel = threading.Event()
        self._resume = threading.Event()
        self._resume.set()
        self._stop = threading.Event()
        self._gen = 0
        self._active: dict[int, requests.Response] = {}
        self._fatal: DownloadError | None = None
        self._fallback = False
        self._ranged = True
        self._auth_fails = 0

        self.total = 0
        self._nblocks = 0
        self._bytes = 0
        self._got: dict[int, int] = {}
        self._done: set[int] = set()
        self._pending: deque[int] = deque()
        self._dirty = False
        self._last_data = time.monotonic()
        self._single_done = threading.Event()
        self._wake = threading.Event()
        self._threads: list[threading.Thread] = []
        self._state_name = "connecting"

    # ------------------------------------------------------------------ control
    def pause(self) -> None:
        self._resume.clear()
        if self._ranged:
            self._kill()

    def resume(self) -> None:
        self._last_data = time.monotonic()
        self._resume.set()

    def cancel(self) -> None:
        self._cancel.set()
        self._resume.set()
        self._kill()

    @property
    def paused(self) -> bool:
        return not self._resume.is_set()

    def _check(self) -> None:
        if self._cancel.is_set():
            raise DownloadError("cancelled")

    def _kill(self) -> None:
        for r in list(self._active.values()):
            try:
                r.close()
            except Exception:
                pass

    def _bump(self) -> None:
        self._gen += 1
        self._kill()

    def _sleep(self, sec: float) -> None:
        end = time.monotonic() + sec
        while time.monotonic() < end and not self._cancel.is_set():
            time.sleep(0.1)

    def _wait_resume(self) -> None:
        while not self._resume.is_set():
            self._check()
            self._resume.wait(0.2)
        self._check()

    def _emit_state(self, name: str) -> None:
        self._state_name = name
        self._on_stats({"state": name, "speed": 0.0, "eta": None, "conns": 0})

    # ------------------------------------------------------------------ probe
    def _probe(self) -> tuple[int, bool]:
        attempt = 0
        rate_hits = 0
        while True:
            self._wait_resume()
            try:
                with requests.get(self._src, headers={**self._headers, "Range": "bytes=0-0"},
                                  stream=True, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT)) as r:
                    sc = r.status_code
                    if sc == 206:
                        cr = r.headers.get("Content-Range", "")
                        total = int(cr.rsplit("/", 1)[-1]) if "/" in cr and cr.rsplit("/", 1)[-1].isdigit() else 0
                        if total > 0:
                            self._url = r.url
                            return total, True
                    elif sc == 200:
                        total = int(r.headers.get("Content-Length") or 0)
                        self._url = r.url
                        return total, False
                    elif sc in (403, 429):
                        rate_hits += 1
                        if rate_hits >= 4:
                            raise DownloadError("rate")
                    elif sc >= 500:
                        pass
                    else:
                        raise DownloadError("http", str(sc))
            except DownloadError:
                raise
            except Exception:
                pass
            attempt += 1
            self._emit_state("reconnecting")
            self._sleep(min(1.5 ** attempt, 10))
            self._check()

    def _refresh_url(self) -> None:
        with self._url_lock:
            if time.monotonic() - self._url_t < 3:
                return
            try:
                with requests.get(self._src, headers={**self._headers, "Range": "bytes=0-0"},
                                  stream=True, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT)) as r:
                    if r.status_code in (200, 206):
                        self._url = r.url
            except Exception:
                pass
            self._url_t = time.monotonic()

    # ------------------------------------------------------------------ state
    def _blen(self, b: int) -> int:
        return min(BLOCK, self.total - b * BLOCK)

    def _load_state(self) -> set[int]:
        meta = None
        try:
            meta = json.loads(self._state_path.read_text(encoding="utf-8"))
        except Exception:
            pass
        try:
            ok = (isinstance(meta, dict) and meta.get("key") == self._key and meta.get("total") == self.total
                  and meta.get("block") == BLOCK and self._part.is_file()
                  and self._part.stat().st_size == self.total)
            if ok:
                return {int(x) for x in meta.get("done", []) if 0 <= int(x) < self._nblocks}
            self._state_path.unlink(missing_ok=True)
            with open(self._part, "wb") as f:
                f.truncate(self.total)
        except OSError as e:
            raise DownloadError("io", str(e)) from e
        return set()

    def _save_state(self) -> None:
        with self._lock:
            done = sorted(self._done)
            self._dirty = False
        data = {"key": self._key, "total": self.total, "block": BLOCK, "done": done}
        tmp = Path(str(self._state_path) + ".tmp")
        try:
            tmp.write_text(json.dumps(data), encoding="utf-8")
            os.replace(tmp, self._state_path)
        except OSError:
            pass

    # ------------------------------------------------------------------ run
    def run(self) -> int:
        try:
            self._emit_state("connecting")
            total, ranged = self._probe()
            self.total = total
            self._ranged = bool(ranged and total > 0)
            if self._ranged:
                self._nblocks = (total + BLOCK - 1) // BLOCK
                self._done = self._load_state()
                self._bytes = sum(self._blen(b) for b in self._done)
                self._pending = deque(b for b in range(self._nblocks) if b not in self._done)
                n = min(self._conns, max(1, len(self._pending)))
                for i in range(n):
                    th = threading.Thread(target=self._worker, args=(i,), daemon=True)
                    self._threads.append(th)
                    th.start()
                if not self._pending:
                    self._stop.set()
                mode = self._monitor()
                if mode == "fallback":
                    self._run_fallback()
            else:
                self._run_fallback()
            return self.total
        finally:
            self._stop.set()
            self._kill()
            for th in self._threads:
                th.join(timeout=5)
            if self._ranged and not self._fallback:
                self._save_state()

    def _run_fallback(self) -> None:
        self._ranged = False
        self._fallback = False
        try:
            self._state_path.unlink(missing_ok=True)
        except OSError:
            pass
        self._stop.clear()
        self._threads = []
        self._bytes = 0
        self._single_done.clear()
        th = threading.Thread(target=self._single_worker, daemon=True)
        self._threads.append(th)
        th.start()
        self._monitor()

    # ------------------------------------------------------------------ ranged workers
    def _take(self) -> int | None:
        with self._lock:
            return self._pending.popleft() if self._pending else None

    def _give_back(self, blk: int) -> None:
        with self._lock:
            self._pending.appendleft(blk)

    def _all_done(self) -> bool:
        with self._lock:
            return len(self._done) >= self._nblocks

    def _worker(self, wid: int) -> None:
        fh = None
        sess = requests.Session()
        fails = 0
        try:
            fh = open(self._part, "r+b", buffering=0)
            while not self._stop.is_set() and not self._cancel.is_set():
                if not self._resume.is_set():
                    self._resume.wait(0.2)
                    continue
                blk = self._take()
                if blk is None:
                    if self._all_done():
                        return
                    self._wake.wait(0.05)
                    continue
                gen = self._gen
                before = self._got.get(blk, 0)
                try:
                    self._fetch(wid, sess, fh, blk, gen)
                    fails = 0
                except _Abort:
                    self._give_back(blk)
                except DownloadError as e:
                    self._give_back(blk)
                    self._fatal = e
                    self._stop.set()
                    return
                except Exception:
                    self._give_back(blk)
                    if self._gen != gen or not self._resume.is_set() or self._cancel.is_set():
                        continue
                    fails = 1 if self._got.get(blk, 0) > before else fails + 1
                    try:
                        sess.close()
                    except Exception:
                        pass
                    sess = requests.Session()
                    self._sleep(min(0.3 * 2 ** (fails - 1), 8))
        except Exception as e:
            self._fatal = DownloadError("unknown", str(e))
            self._stop.set()
        finally:
            try:
                sess.close()
            except Exception:
                pass
            if fh:
                fh.close()

    def _fetch(self, wid: int, sess: requests.Session, fh, blk: int, gen: int) -> None:
        base = blk * BLOCK
        start = base + self._got.get(blk, 0)
        end = base + self._blen(blk) - 1
        if start <= end:
            r = sess.get(self._url, headers={**self._headers, "Range": f"bytes={start}-{end}"},
                         stream=True, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT))
            self._active[wid] = r
            try:
                if self._gen != gen or not self._resume.is_set() or self._cancel.is_set():
                    raise _Abort()
                sc = r.status_code
                if sc == 200:
                    self._fallback = True
                    self._stop.set()
                    raise _Abort()
                if sc in (400, 401, 403, 410):
                    self._auth_fails += 1
                    if self._auth_fails >= MAX_AUTH_FAILS:
                        raise DownloadError("rate" if sc == 403 else "http", str(sc))
                    self._refresh_url()
                    raise _Retry()
                if sc == 429 or sc >= 500:
                    raise _Retry()
                if sc != 206:
                    raise DownloadError("http", str(sc))
                if not r.headers.get("Content-Range", "").startswith(f"bytes {start}-"):
                    raise _Retry()
                fh.seek(start)
                pos = start
                for chunk in r.iter_content(CHUNK):
                    if self._gen != gen or not self._resume.is_set() or self._cancel.is_set():
                        raise _Abort()
                    if not chunk:
                        continue
                    n = min(len(chunk), end + 1 - pos)
                    try:
                        fh.write(chunk[:n])
                    except OSError as e:
                        raise DownloadError("io", str(e)) from e
                    pos += n
                    with self._lock:
                        self._got[blk] = pos - base
                        self._bytes += n
                        self._last_data = time.monotonic()
                    if pos > end:
                        break
                if pos <= end:
                    raise _Retry()
            finally:
                self._active.pop(wid, None)
                try:
                    r.close()
                except Exception:
                    pass
        with self._lock:
            self._done.add(blk)
            self._got.pop(blk, None)
            self._dirty = True
            self._auth_fails = 0
            if len(self._done) >= self._nblocks:
                self._wake.set()

    # ------------------------------------------------------------------ single stream fallback
    def _single_worker(self) -> None:
        fails = 0
        try:
            while not self._stop.is_set() and not self._cancel.is_set():
                if not self._resume.is_set():
                    self._resume.wait(0.2)
                    continue
                gen = self._gen
                try:
                    with self._lock:
                        self._bytes = 0
                    r = requests.get(self._url, headers=self._headers, stream=True,
                                     timeout=(CONNECT_TIMEOUT, READ_TIMEOUT))
                    self._active[0] = r
                    try:
                        if r.status_code in (403, 429) or r.status_code >= 500:
                            raise _Retry()
                        if r.status_code != 200:
                            raise DownloadError("http", str(r.status_code))
                        with open(self._part, "wb") as f:
                            for chunk in r.iter_content(CHUNK):
                                if self._gen != gen or not self._resume.is_set() or self._cancel.is_set():
                                    raise _Abort()
                                if not chunk:
                                    continue
                                try:
                                    f.write(chunk)
                                except OSError as e:
                                    raise DownloadError("io", str(e)) from e
                                with self._lock:
                                    self._bytes += len(chunk)
                                    self._last_data = time.monotonic()
                        if self.total and self._bytes != self.total:
                            raise _Retry()
                        self.total = self.total or self._bytes
                        self._single_done.set()
                        self._wake.set()
                        return
                    finally:
                        self._active.pop(0, None)
                        try:
                            r.close()
                        except Exception:
                            pass
                except _Abort:
                    continue
                except DownloadError as e:
                    self._fatal = e
                    self._stop.set()
                    return
                except Exception:
                    if self._gen != gen or not self._resume.is_set() or self._cancel.is_set():
                        continue
                    fails += 1
                    self._sleep(min(0.5 * 2 ** (fails - 1), 12))
        except Exception as e:
            self._fatal = DownloadError("unknown", str(e))
            self._stop.set()

    # ------------------------------------------------------------------ monitor
    def _complete(self) -> bool:
        if self._ranged:
            return self._all_done()
        return self._single_done.is_set()

    def _monitor(self) -> str:
        now = time.monotonic()
        last_t, last_bytes = now, self._bytes
        ema = 0.0
        peak = 0.0
        slow_since: float | None = None
        last_reconnect = 0.0
        last_save = now
        stall_t0 = now
        warm_until = now + 3.0
        tick = 0
        while True:
            self._wake.wait(0.25)
            self._wake.clear()
            self._check()
            if self._fatal:
                raise self._fatal
            if self._fallback and self._ranged:
                return "fallback"
            if self._complete():
                self._on_progress(self.total, self.total)
                return "done"
            if not self._ranged and self._stop.is_set() and not self._single_done.is_set():
                raise DownloadError("unknown", "worker stopped")
            now = time.monotonic()
            with self._lock:
                b = self._bytes
                dirty = self._dirty
            dt = max(now - last_t, 1e-3)
            inst = max(0.0, (b - last_bytes) / dt)
            paused = not self._resume.is_set()

            if paused:
                ema, peak, slow_since = 0.0, 0.0, None
                stall_t0 = now
                warm_until = now + 3.0
            else:
                ema = inst if ema == 0.0 else ema * 0.85 + inst * 0.15
                if b != last_bytes:
                    stall_t0 = now
                elif now - stall_t0 > STALL_SECS:
                    self._bump()
                    stall_t0 = now
                    last_reconnect = now
                    peak = 0.0
                    warm_until = now + 3.0
                if now >= warm_until:
                    peak = max(ema, peak * 0.995)
                    if peak >= SLOW_MIN_PEAK and ema < peak * SLOW_RATIO:
                        slow_since = slow_since or now
                        if now - slow_since >= SLOW_WINDOW and now - last_reconnect >= RECONNECT_COOLDOWN:
                            self._bump()
                            last_reconnect = now
                            peak = 0.0
                            slow_since = None
                            warm_until = now + 3.0
                    else:
                        slow_since = None

            last_t, last_bytes = now, b
            if dirty and now - last_save >= STATE_SAVE_EVERY and self._ranged:
                self._save_state()
                last_save = now

            tick += 1
            if tick % 2 == 0:
                if paused:
                    state = "paused"
                elif now - self._last_data > NO_DATA_NOTICE:
                    state = "reconnecting"
                else:
                    state = "downloading"
                eta = None
                if ema > 1024 and self.total and state == "downloading":
                    eta = max(0.0, (self.total - b) / ema)
                self._state_name = state
                self._on_progress(min(b, self.total) if self.total else b, self.total)
                self._on_stats({"state": state, "speed": ema if state == "downloading" else 0.0,
                                "eta": eta, "conns": len(self._active)})
