from __future__ import annotations

import threading
import time

from core.config import DEBUG
from core.version import APP_NAME, DESIGNER_NAME, DISCORD_RPC_CLIENT_ID

RETRY_EVERY = 15
KEEPALIVE = 30
LARGE_IMAGE = "icon"


def _log(msg: str) -> None:
    if DEBUG:
        print(f"[rpc] {msg}")


class _Run:
    __slots__ = ("stop", "wake", "thread")

    def __init__(self):
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.thread: threading.Thread | None = None


class DiscordRPC:
    def __init__(self, client_id: str):
        self.client_id = client_id
        self._lock = threading.Lock()
        self._run_state: _Run | None = None
        self._started_at = int(time.time())
        self._payload = {
            "details": f"Using {APP_NAME}",
            "state": f"Designed by @{DESIGNER_NAME}",
            "start": self._started_at,
            "large_image": LARGE_IMAGE,
            "large_text": APP_NAME,
            "instance": False,
        }

    @property
    def running(self) -> bool:
        with self._lock:
            r = self._run_state
        return bool(r and not r.stop.is_set())

    def start(self) -> None:
        with self._lock:
            cur = self._run_state
            if cur is not None and not cur.stop.is_set():
                return
            prev = cur.thread if cur else None
            run = _Run()
            self._run_state = run
        run.thread = threading.Thread(target=self._loop, args=(run, prev),
                                      name="discord-rpc", daemon=True)
        run.thread.start()

    def stop(self, wait: float = 0.0) -> None:
        with self._lock:
            run = self._run_state
        if run is None:
            return
        run.stop.set()
        run.wake.set()
        t = run.thread
        if wait > 0 and t and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=wait)

    def set_enabled(self, on: bool) -> None:
        if on:
            self.start()
        else:
            self.stop()

    def set_status(self, details: str | None = None, state: str | None = None) -> None:
        with self._lock:
            if details is not None:
                self._payload["details"] = details
            if state is not None:
                self._payload["state"] = state
            run = self._run_state
        if run is not None:
            run.wake.set()

    def _snapshot(self) -> dict:
        with self._lock:
            return dict(self._payload)

    def _loop(self, run: _Run, prev: threading.Thread | None) -> None:
        if prev is not None and prev.is_alive():
            prev.join(timeout=3.0)
        try:
            from pypresence import Presence
        except Exception as e:
            _log(f"pypresence unavailable: {e}")
            return

        while not run.stop.is_set():
            client = None
            try:
                client = Presence(self.client_id)
                client.connect()
                _log("connected")
                while not run.stop.is_set():
                    client.update(**self._snapshot())
                    run.wake.wait(KEEPALIVE)
                    run.wake.clear()
            except Exception as e:
                _log(f"{type(e).__name__}: {e}")
            finally:
                if client is not None:
                    try:
                        if run.stop.is_set():
                            client.clear()
                        client.close()
                    except Exception:
                        pass
            run.stop.wait(RETRY_EVERY)


rpc = DiscordRPC(DISCORD_RPC_CLIENT_ID)
