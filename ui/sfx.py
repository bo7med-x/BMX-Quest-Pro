from __future__ import annotations

import base64
import tempfile
import time
import wave
import zlib
from array import array
from pathlib import Path

from PySide6.QtCore import QTimer, QUrl

try:
    from PySide6.QtMultimedia import QSoundEffect
    _HAS_QSE = True
except Exception:
    QSoundEffect = None
    _HAS_QSE = False

try:
    import winsound
except Exception:
    winsound = None

NAMES = ("click", "toggle_on", "toggle_off", "open", "success", "warn", "error", "notify",
         "run_start", "quest_start", "quest_done", "quest_skip", "quest_fail",
         "run_complete", "run_stopped")
VOICES = {"click": 3, "toggle_on": 2, "toggle_off": 2}
REL = {"click": 1.0, "toggle_on": 1.0, "toggle_off": 1.0, "open": 0.9}
GAP_MS = {"click": 35, "toggle_on": 60, "toggle_off": 60}
DEFAULT_GAP_MS = 150
TOASTISH = {"success", "warn", "error", "notify", "open"}
QUIET_AFTER = {"run_complete": 1.8, "run_stopped": 1.2, "notify": 0.9, "error": 0.6, "quest_fail": 0.6}
DEFAULT_VOLUME = 70


def _log(msg: str) -> None:
    try:
        from core import crashlog
        crashlog.log("sfx: " + msg)
    except Exception:
        pass


def _load_wav(name: str) -> bytes | None:
    rel = f"sound/{name}.wav"
    try:
        from core.asset_pack import load_asset
        data = load_asset(rel)
        if data and data[:4] == b"RIFF":
            return data
    except Exception:
        pass
    try:
        from core.config import BASE_DIR
        p = Path(BASE_DIR) / "assets" / rel
        if p.is_file():
            data = p.read_bytes()
            if data[:4] == b"RIFF":
                return data
    except Exception:
        pass
    try:
        from ui._sfx_data import DEFAULT_SOUNDS
        return zlib.decompress(base64.b64decode("".join(DEFAULT_SOUNDS[name])))
    except Exception:
        return None


def _scaled_wav(src: Path, dst: Path, gain: float) -> bool:
    try:
        with wave.open(str(src), "rb") as r:
            params = r.getparams()
            frames = r.readframes(r.getnframes())
        if params.sampwidth != 2:
            return False
        a = array("h")
        a.frombytes(frames)
        a = array("h", (max(-32768, min(32767, int(v * gain))) for v in a))
        with wave.open(str(dst), "wb") as w:
            w.setparams(params)
            w.writeframes(a.tobytes())
        return True
    except Exception:
        return False


class SoundFX:
    def __init__(self):
        self.enabled = True
        self.volume = DEFAULT_VOLUME
        self._armed = False
        self._ready = False
        self._dir: Path | None = None
        self._files: dict[str, Path] = {}
        self._voices: dict[str, list] = {}
        self._idx: dict[str, int] = {}
        self._last: dict[str, float] = {}
        self._quiet_until = 0.0
        self._next_try = 0.0
        self._logged = False
        self._fb_kept = None

    def init_later(self, delay_ms: int = 1500):
        self._armed = True
        QTimer.singleShot(delay_ms, self._init)

    def _linear(self, name: str) -> float:
        return max(0.0, min(1.0, (self.volume / 100.0) ** 1.6 * REL.get(name, 1.0)))

    def _init(self) -> bool:
        if self._ready:
            return True
        now = time.monotonic()
        if now < self._next_try:
            return False
        try:
            d = Path(tempfile.gettempdir()) / "bmx_sfx2"
            d.mkdir(parents=True, exist_ok=True)
            self._dir = d
            for name in NAMES:
                data = _load_wav(name)
                if not data:
                    continue
                f = d / f"{name}.wav"
                try:
                    if not f.is_file() or f.stat().st_size != len(data):
                        f.write_bytes(data)
                except OSError:
                    if not f.is_file():
                        continue
                self._files[name] = f
                if _HAS_QSE:
                    vs = []
                    for _ in range(VOICES.get(name, 1)):
                        e = QSoundEffect()
                        e.setSource(QUrl.fromLocalFile(str(f)))
                        e.setVolume(self._linear(name))
                        vs.append(e)
                    self._voices[name] = vs
                    self._idx[name] = 0
            self._ready = bool(self._files)
            if not self._ready:
                self._fail("no sound files could be prepared")
            return self._ready
        except Exception as ex:                      # noqa
            self._fail(f"init failed: {type(ex).__name__}: {ex}")
            return False

    def _fail(self, why: str):
        self._next_try = time.monotonic() + 10.0
        if not self._logged:
            self._logged = True
            _log(why)

    def play(self, name: str = "click"):
        if not self.enabled or not self._armed or self.volume <= 0:
            return
        now = time.monotonic()
        if name in TOASTISH and now < self._quiet_until:
            return
        if (now - self._last.get(name, 0.0)) * 1000 < GAP_MS.get(name, DEFAULT_GAP_MS):
            return
        if not self._ready and not self._init():
            return
        if name not in self._files:
            name = "click"
            if name not in self._files:
                return
        self._last[name] = now
        q = QUIET_AFTER.get(name)
        if q:
            self._quiet_until = max(self._quiet_until, now + q)
        if not self._play_qt(name):
            self._play_winsound(name)

    def _play_qt(self, name: str) -> bool:
        vs = self._voices.get(name)
        if not vs:
            return False
        i = self._idx.get(name, 0)
        self._idx[name] = (i + 1) % len(vs)
        e = vs[i % len(vs)]
        try:
            if e.status() == QSoundEffect.Status.Error:
                if not self._logged:
                    self._logged = True
                    _log(f"QSoundEffect error on '{name}' (falling back to winsound)")
                return False
            e.play()
            return True
        except Exception:
            return False

    def _play_winsound(self, name: str):
        if winsound is None or self._dir is None:
            return
        src = self._files.get(name)
        if src is None:
            return
        try:
            bucket = int(round(self._linear(name) * 10))
            dst = self._dir / "fb" / f"{name}_{bucket}.wav"
            if not dst.is_file():
                dst.parent.mkdir(exist_ok=True)
                if not _scaled_wav(src, dst, bucket / 10.0):
                    return
            self._fb_kept = dst
            winsound.PlaySound(str(dst), winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except Exception:
            pass

    def set_enabled(self, on: bool):
        self.enabled = bool(on)

    def set_volume(self, pct: int):
        self.volume = max(0, min(100, int(pct)))
        for name, vs in self._voices.items():
            for e in vs:
                try:
                    e.setVolume(self._linear(name))
                except Exception:
                    pass

    def preview(self, name: str = "click"):
        self._last.pop(name, None)
        self._quiet_until = 0.0
        self.play(name)

    def shutdown(self):
        for vs in self._voices.values():
            for e in vs:
                try:
                    e.stop()
                    e.setSource(QUrl())
                except Exception:
                    pass
        self._voices.clear()
        self._ready = False
        self._armed = False
        if winsound is not None:
            try:
                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:
                pass


sfx = SoundFX()
