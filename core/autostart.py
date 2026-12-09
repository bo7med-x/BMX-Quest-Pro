from __future__ import annotations

import os
import sys
from pathlib import Path

_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_VALUE = "BMXQuestPro"
FLAG = "--autostart"


def supported() -> bool:
    return os.name == "nt"


def _command() -> str:
    if "__compiled__" in globals() or getattr(sys, "frozen", False):
        from core.config import BASE_DIR
        exe = Path(BASE_DIR) / "BMX.exe"
        if not exe.is_file():
            exe = Path(sys.executable)
        return f'"{exe}" {FLAG}'
    py = Path(sys.executable)
    pyw = py.with_name("pythonw.exe")
    main = Path(__file__).resolve().parent.parent / "main.py"
    return f'"{pyw if pyw.is_file() else py}" "{main}" {FLAG}'


def is_enabled() -> bool:
    if not supported():
        return False
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, _VALUE)
        return bool(val)
    except OSError:
        return False


def set_enabled(on: bool) -> bool:
    if not supported():
        return False
    try:
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            if on:
                winreg.SetValueEx(k, _VALUE, 0, winreg.REG_SZ, _command())
            else:
                try:
                    winreg.DeleteValue(k, _VALUE)
                except FileNotFoundError:
                    pass
        return True
    except OSError:
        return False


def refresh_path() -> None:
    try:
        if is_enabled():
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_READ) as k:
                cur, _ = winreg.QueryValueEx(k, _VALUE)
            if cur != _command():
                set_enabled(True)
    except Exception:
        pass


def launched_by_autostart() -> bool:
    return FLAG in sys.argv[1:]


def wait_for_network(max_sec: float = 25.0) -> None:
    import socket
    import time
    end = time.monotonic() + max_sec
    while time.monotonic() < end:
        for host in (("1.1.1.1", 443), ("8.8.8.8", 443)):
            try:
                socket.create_connection(host, timeout=2).close()
                return
            except OSError:
                continue
        time.sleep(1.0)
