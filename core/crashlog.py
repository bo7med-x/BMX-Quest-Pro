from __future__ import annotations

import faulthandler
import os
import sys
import threading
import time
import traceback
from pathlib import Path

from core.config import BASE_DIR

MAX_BYTES = 512 * 1024
_fh = None
_lock = threading.Lock()
_qt_handler = None


def log_path() -> Path:
    if os.access(BASE_DIR, os.W_OK):
        return Path(BASE_DIR) / "crash.log"
    base = Path(os.getenv("APPDATA") or Path.home() / ".config") / "BMX"
    try:
        base.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return base / "crash.log"


def log(msg: str) -> None:
    try:
        with _lock:
            line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n"
            if _fh is not None:
                _fh.write(line)
                _fh.flush()
            else:
                with open(log_path(), "a", encoding="utf-8") as f:
                    f.write(line)
    except Exception:
        pass


def _exc_hook(tp, val, tb):
    log("UNCAUGHT EXCEPTION:\n" + "".join(traceback.format_exception(tp, val, tb)))


def _thread_hook(args):
    name = getattr(args.thread, "name", "?")
    log(f"UNCAUGHT EXCEPTION in thread {name}:\n"
        + "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))


def _unraisable_hook(u):
    log(f"UNRAISABLE in {u.object!r}: {u.exc_type.__name__}: {u.exc_value}")


def install() -> None:
    global _fh, _qt_handler
    p = log_path()
    try:
        if p.exists() and p.stat().st_size > MAX_BYTES:
            p.write_text("", encoding="utf-8")
        _fh = open(p, "a", encoding="utf-8", buffering=1)
        _fh.write(f"\n===== start {time.strftime('%Y-%m-%d %H:%M:%S')} pid={os.getpid()} =====\n")
        faulthandler.enable(file=_fh, all_threads=True)
    except Exception:
        _fh = None
    sys.excepthook = _exc_hook
    threading.excepthook = _thread_hook
    sys.unraisablehook = _unraisable_hook
    try:
        from PySide6.QtCore import QtMsgType, qInstallMessageHandler

        def handler(mode, ctx, msg):
            if mode in (QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg):
                where = f"{ctx.file}:{ctx.line}" if getattr(ctx, "file", None) else ""
                log(f"Qt {'FATAL' if mode == QtMsgType.QtFatalMsg else 'CRITICAL'}: {msg} {where}")

        _qt_handler = handler
        qInstallMessageHandler(handler)
    except Exception:
        pass
