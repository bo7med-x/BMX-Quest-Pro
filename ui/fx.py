import math
import random
import time

from PySide6.QtCore import QPointF, QRectF, QTimer, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from ui.theme import CYAN, GOLD, GREEN, PINK, VIOLET

_COLORS = (GOLD, CYAN, PINK, VIOLET, GREEN, "#FFFFFF")


class ConfettiBurst(QWidget):

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self._ps = []
        self._last = time.monotonic()
        self._rain = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self.hide()

    def _spawn(self, x, y, ang, spd, ttl=(2.2, 3.8), shape=None, size=(7, 14)):
        rnd = random
        self._ps.append({
            "x": x, "y": y,
            "vx": math.cos(ang) * spd, "vy": math.sin(ang) * spd,
            "r": rnd.uniform(0, 360), "vr": rnd.uniform(-420, 420),
            "s": rnd.uniform(*size), "life": 0.0, "ttl": rnd.uniform(*ttl),
            "col": QColor(rnd.choice(_COLORS)),
            "shape": shape or rnd.choice(("card", "card", "card", "ribbon", "dot", "star")),
            "wob": rnd.uniform(0, 6.28), "flip": rnd.uniform(0, 6.28), "vf": rnd.uniform(5, 11),
        })

    def celebrate(self, n=130):
        par = self.parentWidget()
        self.setGeometry(par.rect())
        w, h = float(self.width()), float(self.height())
        for side in (0, 1):
            x = 18.0 if side == 0 else w - 18.0
            base = math.radians(-62 if side == 0 else -118)
            for _ in range(int(n)):
                ang = base + random.uniform(-0.45, 0.45)
                self._spawn(x, h - 14.0, ang, random.uniform(520, 1150) * max(0.7, h / 740.0))
        self._rain = 1.6
        self._start()

    def _start(self):
        par = self.parentWidget()
        self._last = time.monotonic()
        self.show()
        self.raise_()
        for nm in ("toast", "grip"):
            w = getattr(par, nm, None)
            if w is not None:
                w.raise_()
        if not self._timer.isActive():
            self._timer.start()

    def burst(self, origin=None, n=140, power=1.0):
        par = self.parentWidget()
        self.setGeometry(par.rect())
        if origin is None:
            origin = QPointF(self.width() / 2, self.height() * 0.42)
        ox, oy = float(origin.x()), float(origin.y())
        rnd = random
        for _ in range(int(n)):
            self._spawn(ox, oy, rnd.uniform(0, math.tau), rnd.uniform(160, 640) * power,
                        ttl=(1.6, 3.0), size=(6, 12))
        self._start()

    def _tick(self):
        now = time.monotonic()
        dt = min(0.05, now - self._last)
        self._last = now
        if self._rain > 0:
            self._rain -= dt
            for _ in range(3):
                self._spawn(random.uniform(0, self.width()), -12.0, math.pi / 2 + random.uniform(-0.3, 0.3),
                            random.uniform(60, 220), ttl=(2.4, 4.0))
        alive = []
        for p in self._ps:
            p["life"] += dt
            if p["life"] >= p["ttl"]:
                continue
            p["vy"] += 760 * dt
            p["vx"] *= (1 - 1.5 * dt)
            p["vy"] *= (1 - 1.1 * dt)
            p["flip"] = p.get("flip", 0.0) + p.get("vf", 6.0) * dt
            p["x"] += p["vx"] * dt + math.sin(p["life"] * 6 + p["wob"]) * 18 * dt
            p["y"] += p["vy"] * dt
            p["r"] += p["vr"] * dt
            alive.append(p)
        self._ps = alive
        if not alive and self._rain <= 0:
            self._timer.stop()
            self.hide()
            return
        self.update()

    def paintEvent(self, _e):
        if not self._ps:
            return
        qp = QPainter(self)
        qp.setRenderHint(QPainter.Antialiasing)
        qp.setPen(Qt.NoPen)
        for p in self._ps:
            k = p["life"] / p["ttl"]
            col = QColor(p["col"])
            col.setAlpha(int(255 * (1 - max(0.0, k - 0.6) / 0.4) if k > 0.6 else 255))
            qp.setBrush(col)
            qp.save()
            qp.translate(p["x"], p["y"])
            qp.rotate(p["r"])
            s = p["s"]
            if p["shape"] in ("card", "rect"):
                fl = math.cos(p.get("flip", 0.0))
                shade = QColor(col)
                shade.setHsv(shade.hue(), shade.saturation(), int(255 * (0.62 + 0.38 * abs(fl))), col.alpha())
                qp.setBrush(shade)
                qp.drawRoundedRect(QRectF(-s / 2 * max(0.08, abs(fl)), -s * 0.36,
                                          s * max(0.08, abs(fl)), s * 0.72), 1.5, 1.5)
            elif p["shape"] == "ribbon":
                bend = math.sin(p.get("flip", 0.0)) * s * 0.35
                qp.setBrush(Qt.NoBrush)
                pen = QPen(col, max(2.0, s * 0.22))
                pen.setCapStyle(Qt.RoundCap)
                qp.setPen(pen)
                path = QPainterPath(QPointF(-s * 0.8, 0))
                path.quadTo(QPointF(0, bend), QPointF(s * 0.8, 0))
                qp.drawPath(path)
                qp.setPen(Qt.NoPen)
            elif p["shape"] == "dot":
                qp.drawEllipse(QPointF(0, 0), s / 2.2, s / 2.2)
            else:
                pts = []
                for i in range(10):
                    rr = s * (0.62 if i % 2 == 0 else 0.26)
                    a = math.pi * i / 5
                    pts.append(QPointF(rr * math.cos(a), rr * math.sin(a)))
                qp.drawPolygon(QPolygonF(pts))
            qp.restore()
