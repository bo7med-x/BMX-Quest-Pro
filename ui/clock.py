"""One shared animation clock for all always-moving widgets (avatars, logo, pulse dots, glow bars).

Before: every widget owned its own QTimer and kept repainting even when the window was
minimized or in the background. Now a single timer drives only visible widgets and goes
idle when the app is not the active window.
"""
import time
import weakref

from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtWidgets import QApplication


class Ticker(QObject):
    INTERVAL = 33

    def __init__(self):
        super().__init__()
        self._items = weakref.WeakSet()
        self._last = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.CoarseTimer)
        self._timer.setInterval(self.INTERVAL)
        self._timer.timeout.connect(self._tick)

    def add(self, widget):
        self._items.add(widget)
        if not self._timer.isActive():
            self._last = time.monotonic()
            self._timer.start()

    def _tick(self):
        now = time.monotonic()
        dt = min(0.1, now - self._last)
        self._last = now
        if not self._items:
            self._timer.stop()
            return
        if QApplication.activeWindow() is None:
            return
        for w in list(self._items):
            try:
                if w.isVisible() and w.advance(dt):
                    w.update()
            except RuntimeError:
                self._items.discard(w)


_ticker = None


def ticker() -> Ticker:
    global _ticker
    if _ticker is None:
        _ticker = Ticker()
    return _ticker
