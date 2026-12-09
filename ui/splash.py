from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path

from PySide6.QtCore import (QBuffer, QByteArray, QElapsedTimer, QEasingCurve, QObject,
                            QPropertyAnimation, QRectF, Qt, QTimer, QUrl, Signal)
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient, QRegion
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget)

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaDevices, QMediaPlayer
    HAS_AUDIO = True
except Exception:
    HAS_AUDIO = False
try:
    from PySide6.QtMultimediaWidgets import QVideoWidget
    HAS_VIDEO = HAS_AUDIO
except Exception:
    HAS_VIDEO = False

from core.config import BASE_DIR
from core.version import APP_NAME
from ui.glowbtn import GlowButton
from ui.i18n import t
from ui.theme import CYAN, GOLD, mk_label
from ui.widgets import GradientLabel, Logo

SOUND_ASSET = "sound/startup.mp3"
VIDEO_ASSET = "splash/splash.mp4"

DEFAULT_MS = 3000
FADE_MS = 350
MEDIA_LOAD_MS = 5000
WATCHDOG_EXTRA_MS = 4000
WATCHDOG_UNKNOWN_MS = 45000
W, H, BAR_H = 800, 450, 92
M = 2
RADIUS = 16


def _asset(name: str) -> bytes | None:
    try:
        from core.asset_pack import load_asset
        data = load_asset(name)
        if data:
            return data
    except Exception:
        pass
    try:
        return (Path(BASE_DIR) / "assets" / name).read_bytes()
    except OSError:
        return None


def _audio_device_ok() -> bool:
    try:
        return not QMediaDevices.defaultAudioOutput().isNull()
    except Exception:
        return False


class _Clip(QObject):

    ended = Signal(bool)
    duration_known = Signal(int)
    REQUIRE_DEVICE = True

    def __init__(self, data: bytes, name: str, volume: float = 1.0, video_widget=None, parent=None):
        super().__init__(parent)
        self._data, self._name = data, name
        self._buf = None
        self._tmp: str | None = None
        self._retried = False
        self._at_end = 0.0
        self.done = False
        self.duration = 0
        self.player = QMediaPlayer(self)
        self._audio_only = video_widget is None
        self.audio = None
        if _audio_device_ok():
            self.audio = QAudioOutput(self)
            self.audio.setVolume(volume)
            self.player.setAudioOutput(self.audio)
        if video_widget is not None:
            self.player.setVideoOutput(video_widget)
        self.player.mediaStatusChanged.connect(self._status)
        self.player.errorOccurred.connect(lambda *_: self._fail())
        self.player.durationChanged.connect(self._dur)

    def _dur(self, d: int):
        if d > 0 and d != self.duration:
            self.duration = int(d)
            self.duration_known.emit(self.duration)

    def _status(self, st):
        if st == QMediaPlayer.MediaStatus.EndOfMedia:
            self._finish(True)
        elif st == QMediaPlayer.MediaStatus.InvalidMedia:
            self._fail()

    def _fail(self):
        if self.done:
            return
        if not self._retried:
            self._retried = True
            try:
                fd, path = tempfile.mkstemp(suffix=Path(self._name).suffix)
                with os.fdopen(fd, "wb") as f:
                    f.write(self._data)
                self._tmp = path
                self.player.stop()
                self.player.setSource(QUrl.fromLocalFile(path))
                self.player.play()
                return
            except Exception:
                pass
        self._finish(False)

    def _finish(self, ok: bool):
        if self.done:
            return
        self.done = True
        self.ended.emit(ok)

    def play(self):
        if self.audio is None and self._audio_only and self.REQUIRE_DEVICE:
            self._retried = True
            QTimer.singleShot(0, lambda: self._finish(False))
            return
        try:
            ba = QByteArray(self._data)
            self._buf = QBuffer(self)
            self._buf.setData(ba)
            self._buf.open(QBuffer.OpenModeFlag.ReadOnly)
            self.player.setSourceDevice(self._buf, QUrl.fromLocalFile(self._name))
            self.player.play()
        except Exception:
            self._fail()

    def poll(self):
        if self.done or self.duration <= 0:
            return
        if self.player.position() >= self.duration - 30:
            now = time.monotonic()
            self._at_end = self._at_end or now
            if now - self._at_end > 0.4:
                self._finish(True)
        else:
            self._at_end = 0.0

    def fraction(self) -> float:
        if self.done:
            return 1.0
        if self.duration > 0:
            return max(0.0, min(1.0, self.player.position() / self.duration))
        return 0.0

    def stop(self):
        self.done = True
        try:
            self.player.stop()
            self.player.setSource(QUrl())
        except Exception:
            pass
        if self._tmp:
            try:
                os.remove(self._tmp)
            except OSError:
                pass
            self._tmp = None


class _Progress(QWidget):
    H = 8

    def __init__(self):
        super().__init__()
        self.setFixedHeight(self.H + 8)
        self._v = 0.0

    def set_value(self, v: float):
        v = max(0.0, min(1.0, v))
        if abs(v - self._v) > 0.0005:
            self._v = v
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(0, 4, self.width(), self.H)
        rad = self.H / 2
        p.setPen(QPen(QColor(255, 255, 255, 22), 1))
        p.setBrush(QColor(255, 255, 255, 20))
        p.drawRoundedRect(r.adjusted(.5, .5, -.5, -.5), rad, rad)
        w = r.width() * self._v
        if w > 2:
            g = QLinearGradient(0, 0, r.width(), 0)
            g.setColorAt(0, QColor(GOLD))
            g.setColorAt(0.5, QColor(124, 92, 252))
            g.setColorAt(1, QColor(CYAN))
            fill = QRectF(r.left(), r.top(), w, r.height())
            for i, a in ((4, 18), (2, 34)):
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(0, 229, 255, a))
                p.drawRoundedRect(fill.adjusted(-i, -i, i, i), rad + i, rad + i)
            p.setBrush(g)
            p.drawRoundedRect(fill, rad, rad)
            p.setBrush(QColor(255, 255, 255, 70))
            p.drawRoundedRect(QRectF(fill.left() + 2, fill.top() + 1, max(0.0, w - 4), 2), 1, 1)
            hx = fill.right()
            hg = QRadialGradient(hx, fill.center().y(), 9)
            hg.setColorAt(0, QColor(255, 255, 255, 230))
            hg.setColorAt(1, QColor(255, 255, 255, 0))
            p.setBrush(hg)
            p.drawEllipse(QRectF(hx - 9, fill.center().y() - 9, 18, 18))


class _Bar(QWidget):

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        rad = RADIUS - 2
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, -rad, w, h + rad), rad, rad)
        p.setClipPath(clip)
        g = QLinearGradient(0, 0, 0, h)
        g.setColorAt(0, QColor("#151C3A"))
        g.setColorAt(1, QColor("#0C1226"))
        p.fillRect(self.rect(), g)
        rg = QRadialGradient(w / 2, h * 0.95, w * 0.5)
        rg.setColorAt(0, QColor(124, 92, 252, 70))
        rg.setColorAt(0.55, QColor(0, 229, 255, 16))
        rg.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(self.rect(), rg)
        hl = QLinearGradient(0, 0, w, 0)
        hl.setColorAt(0, QColor(246, 183, 60, 0))
        hl.setColorAt(0.5, QColor(255, 255, 255, 46))
        hl.setColorAt(1, QColor(0, 229, 255, 0))
        p.setPen(QPen(hl, 1))
        p.drawLine(0, 0, w, 0)


class _Stage(QWidget):

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setAlignment(Qt.AlignCenter)
        lay.setSpacing(14)
        lay.addStretch(1)
        lay.addWidget(Logo(124), 0, Qt.AlignHCenter)
        lay.addWidget(GradientLabel(APP_NAME, 40, brand=True), 0, Qt.AlignHCenter)
        lay.addWidget(mk_label("@BO7MEDX", "muted"), 0, Qt.AlignHCenter)
        lay.addStretch(1)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0A0E1A"))
        g = QRadialGradient(self.width() / 2, self.height() * 0.42, self.width() * 0.55)
        g.setColorAt(0, QColor(124, 92, 252, 70))
        g.setColorAt(0.6, QColor(0, 229, 255, 14))
        g.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(self.rect(), g)


class SplashScreen(QWidget):
    finished = Signal()

    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setFixedSize(W - 2 + 2 * M, H + BAR_H - 2 + 2 * M)
        self._ended = False
        self._clips: list[_Clip] = []
        self._video_clip: _Clip | None = None
        self._video_failed = False
        self._min_hold = 0
        self._clock = QElapsedTimer()

        sound = _asset(SOUND_ASSET) if HAS_AUDIO else None
        video = _asset(VIDEO_ASSET) if HAS_VIDEO else None

        root = QVBoxLayout(self)
        root.setContentsMargins(M, M, M, M)
        root.setSpacing(0)
        self._pages = QStackedWidget()
        self._pages.setFixedSize(W - 2, H)
        self._stage = _Stage()
        self._pages.addWidget(self._stage)
        self._vw = None
        if video:
            self._vw = QVideoWidget()
            self._vw.setAspectRatioMode(Qt.KeepAspectRatio)
            self._vw.setStyleSheet("background:#070A14;")
            self._pages.addWidget(self._vw)
            self._pages.setCurrentWidget(self._vw)
        root.addWidget(self._pages)

        bar = _Bar()
        bar.setFixedHeight(BAR_H - 2)
        bl = QVBoxLayout(bar)
        bl.setContentsMargins(44, 12, 44, 6)
        bl.setSpacing(2)
        self.progress = _Progress()
        bl.addWidget(self.progress)
        row = QHBoxLayout()
        row.addStretch(1)
        self.skip_btn = GlowButton(t("splash_skip"), "orb", icon="skip", px=15, h=36, pad=26, min_w=150,
                                   radius=18, margin=6)
        self.skip_btn.clicked.connect(self.skip)
        row.addWidget(self.skip_btn)
        row.addStretch(1)
        bl.addLayout(row)
        root.addWidget(bar)

        if video:
            vc = _Clip(video, "splash.mp4", volume=0.0 if sound else 1.0, video_widget=self._vw, parent=self)
            vc.ended.connect(lambda ok, c=vc: self._clip_ended(c, ok, is_video=True))
            self._clips.append(vc)
            self._video_clip = vc
        if sound:
            sc = _Clip(sound, "startup.mp3", parent=self)
            sc.ended.connect(lambda ok, c=sc: self._clip_ended(c, ok))
            self._clips.append(sc)
        for c in self._clips:
            c.duration_known.connect(lambda _d: self._arm_watchdog())
        if not self._clips:
            self._min_hold = DEFAULT_MS

        self._tick_t = QTimer(self)
        self._tick_t.setInterval(16)
        self._tick_t.timeout.connect(self._tick)
        self._watch = QTimer(self)
        self._watch.setSingleShot(True)
        self._watch.timeout.connect(self._end)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        full = QRectF(self.rect())
        edge = QLinearGradient(full.topLeft(), full.bottomRight())
        edge.setColorAt(0, QColor(GOLD))
        edge.setColorAt(0.5, QColor(124, 92, 252))
        edge.setColorAt(1, QColor(CYAN))
        p.setPen(Qt.NoPen)
        p.setBrush(edge)
        p.drawRoundedRect(full, RADIUS, RADIUS)
        r = full.adjusted(M, M, -M, -M)
        bg = QLinearGradient(r.topLeft(), r.bottomLeft())
        bg.setColorAt(0, QColor("#0B1020"))
        bg.setColorAt(1, QColor("#070A14"))
        p.setBrush(bg)
        p.drawRoundedRect(r, RADIUS - M, RADIUS - M)
        y = self._pages.geometry().bottom() + 1
        p.setPen(QPen(QColor(255, 255, 255, 22), 1))
        p.drawLine(int(r.left() + 18), y, int(r.right() - 18), y)

    def _round_pages(self):
        w, h = self._pages.width(), self._pages.height()
        rad = RADIUS - 2
        path = QPainterPath()
        path.addRoundedRect(0, 0, w, h + rad, rad, rad)
        self._pages.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def showEvent(self, e):
        super().showEvent(e)
        self._round_pages()
        outer = QPainterPath()
        outer.addRoundedRect(QRectF(self.rect()), RADIUS, RADIUS)
        self.setMask(QRegion(outer.toFillPolygon().toPolygon()))

    # ── life cycle ──
    def start(self):
        scr = QApplication.primaryScreen()
        if scr is not None:
            self.move(scr.availableGeometry().center() - self.rect().center())
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self.activateWindow()
        self.skip_btn.setFocus()
        a = QPropertyAnimation(self, b"windowOpacity", self)
        a.setDuration(FADE_MS)
        a.setStartValue(0.0)
        a.setEndValue(1.0)
        a.setEasingCurve(QEasingCurve.OutCubic)
        a.start()
        self._fade_in = a
        self._clock.start()
        self._tick_t.start()
        self._arm_watchdog()
        for c in list(self._clips):
            c.play()
        QTimer.singleShot(MEDIA_LOAD_MS, self._media_guard)

    def _media_guard(self):
        if self._ended:
            return
        for c in list(self._clips):
            if not c.done and c.duration <= 0:
                c.stop()
                c.done = True
                self._clip_ended(c, False, is_video=(c is self._video_clip))

    def _arm_watchdog(self):
        durs = [c.duration for c in self._required() if c.duration > 0]
        self._watch.start(max(durs) + WATCHDOG_EXTRA_MS if durs else WATCHDOG_UNKNOWN_MS)

    def _clip_ended(self, clip: _Clip, ok: bool, is_video: bool = False):
        if not ok:
            self._min_hold = DEFAULT_MS
            if is_video:
                self._video_failed = True
                self._pages.setCurrentWidget(self._stage)
        self._check_done()

    def _required(self) -> list[_Clip]:
        if self._video_clip is not None and not self._video_failed:
            return [self._video_clip]
        return self._clips

    def _check_done(self):
        if self._ended:
            return
        if all(c.done for c in self._required()) and self._clock.elapsed() >= self._min_hold:
            self._end()

    def _tick(self):
        if self._ended:
            return
        for c in self._clips:
            c.poll()
        req = self._required()
        if any(not c.done for c in req):
            v = min(c.fraction() for c in req)
        else:
            v = self._clock.elapsed() / self._min_hold if self._min_hold else 1.0
        self.progress.set_value(v)
        self._check_done()

    def skip(self):
        self._end()

    def _end(self):
        if self._ended:
            return
        self._ended = True
        self._tick_t.stop()
        self._watch.stop()
        self.progress.set_value(1.0)
        for c in self._clips:
            c.stop()
        self.finished.emit()
        a = QPropertyAnimation(self, b"windowOpacity", self)
        a.setDuration(FADE_MS)
        a.setStartValue(self.windowOpacity())
        a.setEndValue(0.0)
        a.finished.connect(self.close)
        a.start()
        self._fade_out = a

    # ── input ──
    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Escape, Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.skip()
            return
        super().keyPressEvent(e)

    def closeEvent(self, e):
        if not self._ended:
            e.ignore()
            self._end()
            return
        super().closeEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#0A0E1A"))
        p.setPen(QPen(QColor(255, 255, 255, 38), 1))
        p.drawRect(self.rect().adjusted(0, 0, -1, -1))
