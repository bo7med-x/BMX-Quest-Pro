import math
import time
from PySide6.QtCore import (QPointF, QPropertyAnimation, QRectF, QTimer, Qt)
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient)
from PySide6.QtWidgets import (QGraphicsOpacityEffect, QVBoxLayout, QWidget)
from ui import icons
from ui.i18n import t
from ui.theme import GREEN, CYAN, GOLD, PINK, VIOLET, mk_label


def _comet(p, rect, head, span, color, width, cw=True, steps=20):
    step = span / steps
    for i in range(steps):
        col = QColor(color)
        col.setAlpha(int(255 * (1 - i / steps) ** 1.8))
        pen = QPen(col, width)
        pen.setCapStyle(Qt.FlatCap)
        p.setPen(pen)
        start = head + i * step if cw else head - (i + 1) * step
        p.drawArc(rect, int(start * 16), int(step * 16) + 6)
    r = rect.width() / 2
    cx, cy = rect.center().x(), rect.center().y()
    hx = cx + r * math.cos(math.radians(head))
    hy = cy - r * math.sin(math.radians(head))
    p.setPen(Qt.NoPen)
    halo = QColor(color)
    halo.setAlpha(70)
    p.setBrush(halo)
    p.drawEllipse(QPointF(hx, hy), width * 1.25, width * 1.25)
    p.setBrush(QColor(255, 255, 255, 235))
    p.drawEllipse(QPointF(hx, hy), width * 0.5, width * 0.5)


def draw_ring(p, c, s, *, t, disp, has_pct, spin, caption="", shock=None, check=0.0,
              tint=None, dpr=2.0):
    p.save()
    old_dir = p.layoutDirection()
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    p.setLayoutDirection(Qt.LeftToRight)
    pulse = 0.5 + 0.5 * math.sin(t * 2.2)

    w = max(5.0, s * 0.072)
    R = s * 0.5 - w * 1.25 - 3
    rect = QRectF(c.x() - R, c.y() - R, 2 * R, 2 * R)

    g = QRadialGradient(c, s * 0.5)
    c0 = QColor(tint or CYAN)
    c0.setAlpha(int(26 + 30 * pulse))
    c1 = QColor(VIOLET)
    c1.setAlpha(0)
    g.setColorAt(0.55, c0)
    g.setColorAt(1.0, c1)
    p.setPen(Qt.NoPen)
    p.setBrush(QBrush(g))
    p.drawEllipse(c, s * 0.5, s * 0.5)

    p.setBrush(QColor(8, 10, 22, 190))
    p.setPen(QPen(QColor(255, 255, 255, 18), 1))
    p.drawEllipse(c, R + w * 0.5, R + w * 0.5)
    track = QPen(QColor(255, 255, 255, 30), w)
    track.setCapStyle(Qt.RoundCap)
    p.setBrush(Qt.NoBrush)
    p.setPen(track)
    p.drawEllipse(rect)

    if has_pct and disp > 0.4:
        frac = min(disp, 100.0) / 100.0
        span = -int(frac * 360 * 16)
        cg = QConicalGradient(c, 90)
        cg.setColorAt(1.0, QColor(GOLD))
        cg.setColorAt(0.66, QColor(PINK))
        cg.setColorAt(0.33, QColor(VIOLET))
        cg.setColorAt(0.0, QColor(CYAN))
        soft = QPen(QColor(255, 184, 0, 40), w * 1.9)
        soft.setCapStyle(Qt.RoundCap)
        p.setPen(soft)
        p.drawArc(rect, 90 * 16, span)
        pen = QPen(QBrush(cg), w)
        pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        p.drawArc(rect, 90 * 16, span)
        if frac < 0.995:
            ang = math.radians(90 - frac * 360)
            hx, hy = c.x() + R * math.cos(ang), c.y() - R * math.sin(ang)
            p.setPen(Qt.NoPen)
            halo = QColor(CYAN)
            halo.setAlpha(80)
            p.setBrush(halo)
            p.drawEllipse(QPointF(hx, hy), w * 0.95, w * 0.95)
            p.setBrush(QColor(255, 255, 255, 240))
            p.drawEllipse(QPointF(hx, hy), w * 0.38, w * 0.38)

    if spin:
        p.setBrush(Qt.NoBrush)
        _comet(p, rect, 90 - 220 * t, 95, CYAN if not has_pct else "#FFFFFF",
               w * (0.55 if not has_pct else 0.35), True)

    if shock is not None and 0.0 <= shock < 1.0:
        k = shock
        p.setBrush(Qt.NoBrush)
        for colr, dly in ((GREEN, 0.0), (CYAN, 0.12), (GOLD, 0.24)):
            kk = (k - dly) / (1.0 - dly)
            if 0.0 < kk < 1.0:
                col = QColor(colr)
                col.setAlpha(int(200 * (1 - kk) ** 1.5))
                p.setPen(QPen(col, max(1.0, w * (1.0 - kk))))
                rr = R * (0.8 + 0.28 * kk) + w * 0.5
                p.drawEllipse(c, rr, rr)

    if check > 0.0:
        k = min(1.0, check)
        pop = k if k < 0.6 else 1.0 + 0.16 * math.sin((k - 0.6) / 0.4 * math.pi)
        sz = max(10, int(s * 0.46 * max(0.2, pop)))
        p.setOpacity(min(1.0, k * 1.8))
        p.drawPixmap(int(c.x() - sz / 2), int(c.y() - sz / 2),
                     icons.pixmap("check", GREEN, sz, dpr))
        p.setOpacity(1.0)
    elif has_pct:
        f = QFont()
        f.setPixelSize(max(16, int(s * 0.235)))
        f.setWeight(QFont.Black)
        p.setFont(f)
        shift = s * 0.05 if caption else 0.0
        tr_ = QRectF(c.x() - R, c.y() - s * 0.15 - shift, 2 * R, s * 0.30)
        txt = f"{int(round(disp))}%"
        p.setPen(QColor("#FFFFFF"))
        p.drawText(tr_, Qt.AlignCenter, txt)
        if caption:
            f2 = QFont()
            f2.setPixelSize(max(12, int(s * 0.095)))
            f2.setWeight(QFont.DemiBold)
            p.setFont(f2)
            p.setPen(QColor("#9FB0C8"))
            p.drawText(QRectF(c.x() - R, c.y() + s * 0.10, 2 * R, s * 0.14),
                       Qt.AlignCenter, caption)
    else:
        sz = int(s * 0.27)
        p.setOpacity((0.55 + 0.45 * pulse) if spin else 0.35)
        p.drawPixmap(int(c.x() - sz / 2), int(c.y() - sz / 2),
                     icons.pixmap("bolt", "#FFFFFF", sz, dpr))
    p.setLayoutDirection(old_dir)
    p.restore()


class Loader(QWidget):

    def __init__(self, size=96, spinning=True, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._spin = bool(spinning)
        self._target = None
        self._disp = 0.0
        self._caption = ""
        self._shock = None
        self._check_on = False
        self._check_t0 = None
        self._t0 = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._tick)

    # ── API ──
    def set_spinning(self, on):
        self._spin = bool(on)
        self.update()

    def set_percent(self, v):
        self._target = None if v is None else max(0.0, min(100.0, float(v)))
        self.update()

    def set_caption(self, s):
        self._caption = s or ""
        self.update()

    def set_check(self, on):
        on = bool(on)
        if on and not self._check_on:
            self._check_t0 = time.monotonic()
        if not on:
            self._check_t0 = None
        self._check_on = on
        self.update()

    def reset(self):
        self._disp = 0.0
        self._shock = None
        self._check_on = False
        self._check_t0 = None
        self.update()

    def shown_percent(self):
        return self._disp

    # ── life ──
    def showEvent(self, e):
        super().showEvent(e)
        self._timer.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._timer.stop()

    def _tick(self):
        moved = False
        if self._target is not None:
            d = self._target - self._disp
            if abs(d) > 0.05:
                self._disp += d * (0.34 if self._target >= 100.0 else 0.16)
                moved = True
            else:
                self._disp = self._target
            if (self._target >= 100.0 and self._disp >= 99.4 and self._shock is None):
                self._shock = time.monotonic()
            elif self._target < 99.0:
                self._shock = None
        if self._spin or moved or self._shock is not None or self._check_t0 is not None:
            self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        now = time.monotonic()
        shock = None
        if self._shock is not None:
            shock = (now - self._shock) / 0.85
        check = 0.0
        if self._check_on and self._check_t0 is not None:
            check = min(1.0, (now - self._check_t0) / 0.55)
        draw_ring(p, QPointF(self.width() / 2, self.height() / 2),
                  float(min(self.width(), self.height())),
                  t=now - self._t0, disp=self._disp, has_pct=self._target is not None,
                  spin=self._spin, caption=self._caption, shock=shock, check=check,
                  dpr=self.devicePixelRatioF())


class Spinner(Loader):

    def __init__(self, size=60):
        super().__init__(size, True)


class BusyBar(QWidget):

    SHOW_DELAY = 0.25
    SAFETY = 30.0
    TOP = 50

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._depth = 0
        self._t0 = 0.0
        self._ph = 0.0
        self._tick = QTimer(self)
        self._tick.setInterval(33)
        self._tick.timeout.connect(self._step)
        self.hide()

    def place(self):
        par = self.parentWidget()
        self.setGeometry(0, self.TOP, par.width(), 3)

    def _stop(self):
        self._tick.stop()
        self.hide()

    def _step(self):
        now = time.monotonic()
        if self._depth <= 0 or now - self._t0 > self.SAFETY:
            self._depth = 0
            self._stop()
            return
        if now - self._t0 >= self.SHOW_DELAY:
            if not self.isVisible():
                self.place()
                self.show()
                self.raise_()
            self._ph = (self._ph + 0.022) % 1.0
            self.update()

    # ── API ──
    def start(self, text=""):
        if self._depth == 0:
            self._t0 = time.monotonic()
            self._tick.start()
        self._depth += 1

    def done(self):
        self._depth = max(0, self._depth - 1)
        if self._depth == 0:
            self._stop()

    def reset(self):
        self._depth = 0
        self._stop()

    def flash(self, text="", ms=0):
        return

    def set_text(self, text):
        return

    def paintEvent(self, _e):
        p = QPainter(self)
        w, h = float(self.width()), float(self.height())
        p.fillRect(QRectF(0, 0, w, h), QColor(255, 255, 255, 14))
        seg = w * 0.32
        x = self._ph * (w + seg) - seg
        g = QLinearGradient(x, 0, x + seg, 0)
        g.setColorAt(0.0, QColor(246, 183, 60, 0))
        g.setColorAt(0.5, QColor(0, 229, 255, 230))
        g.setColorAt(1.0, QColor(124, 92, 252, 0))
        p.fillRect(QRectF(0, 0, w, h), QBrush(g))


BusyOverlay = BusyBar
