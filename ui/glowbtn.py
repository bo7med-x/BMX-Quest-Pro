import math
import random
import time

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath,
                           QPen, QPolygonF)
from PySide6.QtWidgets import QAbstractButton, QSizePolicy

from ui import icons
from ui.clock import ticker

CYCLE = 3.4
SWEEP = 0.95

def _c(x):
    return QColor(*x) if isinstance(x, tuple) else QColor(x)


def _lc(a, b, k):
    a, b = _c(a), _c(b)
    return QColor(int(a.red() + (b.red() - a.red()) * k), int(a.green() + (b.green() - a.green()) * k),
                  int(a.blue() + (b.blue() - a.blue()) * k), int(a.alpha() + (b.alpha() - a.alpha()) * k))


_PAL = {
    "gold": dict(stops=((0, "#FFE08A"), (.55, "#F9BE3E"), (1, "#EE9B14")),
                 hstops=((0, "#FFEDB0"), (.55, "#FFCB55"), (1, "#F7AA28")),
                 border="#B57600", hborder="#B57600", top=(255, 255, 255, 178), htop=(255, 255, 255, 242),
                 bottom="#9E6700", hbottom="#9E6700", fg="#1B1300", hfg="#1B1300",
                 glow="#FFB52E", gloss=70, shine=150, anim=True),
    "stop": dict(stops=((0, "#FF8190"), (.55, "#FF5468"), (1, "#D82440")),
                 hstops=((0, "#FF9CA8"), (.55, "#FF6A7B"), (1, "#E8354F")),
                 border="#9A1328", hborder="#9A1328", top=(255, 255, 255, 115), htop=(255, 255, 255, 204),
                 bottom="#7A0F20", hbottom="#7A0F20", fg="#FFFFFF", hfg="#FFFFFF",
                 glow="#FF5468", gloss=60, shine=130, anim=True),
    "glass": dict(stops=((0, (255, 255, 255, 24)), (1, (255, 255, 255, 8))),
                  hstops=((0, (56, 214, 240, 61)), (1, (56, 214, 240, 15))),
                  border=(255, 255, 255, 31), hborder=(56, 214, 240, 166),
                  top=(255, 255, 255, 66), htop=(170, 244, 255, 230),
                  bottom=(56, 214, 240, 82), hbottom="#38D6F0", fg="#D6E0F2", hfg="#FFFFFF",
                  glow="#38D6F0", gloss=0, shine=80, anim=False),
    "orb": dict(stops=((0, (246, 183, 60, 66)), (1, (246, 183, 60, 20))),
                hstops=((0, (246, 183, 60, 153)), (1, (238, 155, 20, 107))),
                border=(246, 183, 60, 140), hborder=(255, 210, 110, 255),
                top=(255, 220, 140, 204), htop=(255, 235, 170, 255),
                bottom=(238, 155, 20, 217), hbottom="#F6B73C", fg="#F6B73C", hfg="#FFFFFF",
                glow="#F6B73C", gloss=0, shine=95, anim=False),
    "off": dict(stops=((0, (255, 255, 255, 6)), (1, (255, 255, 255, 6))),
                hstops=((0, (255, 255, 255, 6)), (1, (255, 255, 255, 6))),
                border=(255, 255, 255, 13), hborder=(255, 255, 255, 13), top=(255, 255, 255, 13),
                htop=(255, 255, 255, 13), bottom=(255, 255, 255, 13), hbottom=(255, 255, 255, 13),
                fg=(255, 255, 255, 71), hfg=(255, 255, 255, 71), glow=None, gloss=0, shine=0, anim=False),
}
_PAL["tab"] = _PAL["glass"]
RADIUS = 12


def paint_glow_button(p: QPainter, rect, kind="gold", label="", *, enabled=True, hover=0.0,
                      press=0.0, t=0.0, phase=0.0, icon=None, px=16, rtl=False, radius=None):
    if not enabled:
        kind = "off"
    pal = _PAL.get(kind, _PAL["gold"])
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)

    r = QRectF(rect)
    if press > 0.01:
        r = r.adjusted(1.2 * press, 1.2 * press, -1.2 * press, -1.2 * press)
    rad = min(radius if radius is not None else RADIUS, r.height() / 2)
    body = QPainterPath()
    body.addRoundedRect(r, rad, rad)

    if pal["glow"]:
        pulse = 0.5 + 0.5 * math.sin(t * 2.3 + phase * 2.0)
        strength = ((0.28 + 0.30 * pulse) if pal["anim"] else 0.0) + hover * (0.9 if pal["anim"] else 0.7)
        if strength > 0.02:
            for i in range(1, 7):
                g = QPainterPath()
                g.addRoundedRect(r.adjusted(-i * 1.6, -i * 1.6, i * 1.6, i * 1.6), rad + i * 1.6, rad + i * 1.6)
                q = QColor(pal["glow"])
                q.setAlpha(int(max(0, 26 * strength * (1 - i / 7.0))))
                p.fillPath(g, q)

    g = QLinearGradient(r.left(), r.top(), r.left(), r.bottom())
    for (pos, c1), (_p2, c2) in zip(pal["stops"], pal["hstops"]):
        g.setColorAt(pos, _lc(c1, c2, hover))
    p.fillPath(body, g)

    if pal["gloss"]:
        gr = QRectF(r.left() + 2, r.top() + 2, r.width() - 4, r.height() * 0.42)
        gp = QPainterPath()
        gp.addRoundedRect(gr, max(2.0, rad - 2), max(2.0, rad - 2))
        gg = QLinearGradient(gr.left(), gr.top(), gr.left(), gr.bottom())
        gg.setColorAt(0.0, QColor(255, 255, 255, int(pal["gloss"] + 30 * hover)))
        gg.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillPath(gp, gg)

    if pal["shine"] and (pal["anim"] or hover > 0.05):
        speed = 1.0 if pal["anim"] else 1.3
        k = ((t * speed + phase) % CYCLE) / SWEEP
        if k < 1.0:
            w = r.width()
            bw = max(34.0, w * 0.30)
            skew = r.height() * 0.55
            x = r.left() - bw - skew + (w + 2 * bw + skew) * (k * k * (3 - 2 * k))
            poly = QPolygonF([QPointF(x + skew, r.top()), QPointF(x + skew + bw, r.top()),
                              QPointF(x + bw, r.bottom()), QPointF(x, r.bottom())])
            sg = QLinearGradient(x, 0, x + bw + skew, 0)
            sg.setColorAt(0.0, QColor(255, 255, 255, 0))
            sg.setColorAt(0.5, QColor(255, 255, 255, int(pal["shine"] + 70 * hover)))
            sg.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.setClipPath(body)
            p.setPen(Qt.NoPen)
            p.setBrush(sg)
            p.drawPolygon(poly)
            p.setClipping(False)

    if press > 0.01:
        p.fillPath(body, QColor(0, 0, 0, int(46 * press)))

    bw_ = 1.0
    ins = QPainterPath()
    ins.addRoundedRect(r.adjusted(bw_ / 2, bw_ / 2, -bw_ / 2, -bw_ / 2), rad, rad)
    p.setBrush(Qt.NoBrush)
    p.setPen(QPen(_lc(pal["border"], pal["hborder"], hover), bw_))
    p.drawPath(ins)
    p.save()
    p.setClipRect(QRectF(r.left(), r.top(), r.width(), rad * 0.85))
    p.setPen(QPen(_lc(pal["top"], pal["htop"], hover), bw_))
    p.drawPath(ins)
    p.restore()
    p.save()
    lift = 2.0 - press
    p.setClipRect(QRectF(r.left(), r.bottom() - max(3.0, rad * 0.8), r.width(), rad))
    ins2 = QPainterPath()
    ins2.addRoundedRect(r.adjusted(lift / 2, lift / 2, -lift / 2, -lift / 2), rad, rad)
    p.setPen(QPen(_lc(pal["bottom"], pal["hbottom"], hover), lift))
    p.drawPath(ins2)
    p.restore()

    dy = 2.0 * press
    fg = _lc(pal["fg"], pal["hfg"], hover)
    f = QFont()
    f.setPixelSize(px)
    f.setWeight(QFont.Bold)
    fm = QFontMetrics(f)
    tw = fm.horizontalAdvance(label) if label else 0
    ic = int(px * 1.1) if icon else 0
    gap = 8 if (icon and label) else 0
    total = ic + gap + tw
    x0 = r.center().x() - total / 2
    if icon:
        ix = x0 + (tw + gap if rtl else 0)
        p.drawPixmap(QPointF(ix, r.center().y() - ic / 2 + dy),
                     icons.pixmap(icon, _lc("#1A1D46", QColor(fg.red(), fg.green(), fg.blue()),
                                            fg.alpha() / 255.0).name(), ic, 2.0, 2.1))
    if label:
        tx = x0 + (0 if rtl else ic + gap)
        p.setFont(f)
        p.setPen(fg)
        p.drawText(QRectF(tx, r.top() + dy, tw + 6, r.height()),
                   Qt.AlignVCenter | Qt.AlignAbsolute | Qt.AlignLeft, label)
    p.restore()


class GlowButton(QAbstractButton):
    M = 10

    def __init__(self, text="", kind="gold", icon=None, px=16, h=44, pad=26, radius=None, min_w=0,
                 margin=10):
        super().__init__()
        self.M = margin
        self._press = 0.0
        self._kind, self._icon, self._px, self._h, self._pad = kind, icon, px, h, pad
        self._radius, self._min_w = radius, min_w
        self.setText(text)
        self._hover = self._htgt = 0.0
        self._t = random.random() * CYCLE
        self._phase = random.random() * CYCLE
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.NoFocus)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        ticker().add(self)

    def set_kind(self, kind):
        if kind != self._kind:
            self._kind = kind
            self.update()

    def set_icon(self, name):
        self._icon = name
        self.updateGeometry()
        self.update()

    def setText(self, text):
        super().setText(text)
        self.updateGeometry()

    def _eff_kind(self):
        if self.isCheckable():
            return "gold" if self.isChecked() else "tab"
        return self._kind

    def sizeHint(self):
        f = QFont()
        f.setPixelSize(self._px)
        f.setWeight(QFont.Bold)
        tw = QFontMetrics(f).horizontalAdvance(self.text())
        ic = (int(self._px * 1.05) + 8) if self._icon else 0
        w = max(self._min_w, tw + ic + 2 * self._pad)
        return QSize(int(w) + 2 * self.M, self._h + 2 * self.M)

    def minimumSizeHint(self):
        return self.sizeHint()

    def advance(self, dt):
        self._t += dt
        d = self._htgt - self._hover
        if abs(d) > 0.002:
            self._hover += d * min(1.0, dt * 13.0)
        else:
            self._hover = self._htgt
        tgt = 1.0 if self.isDown() else 0.0
        pd = tgt - self._press
        if abs(pd) > 0.01:
            self._press += pd * min(1.0, dt * 28.0)
        else:
            self._press = tgt
        k = self._eff_kind() if self.isEnabled() else "off"
        return abs(pd) > 0.01 or bool(_PAL[k]["anim"] and self.isEnabled()) or abs(d) > 0.002 or self._hover > 0.01

    def enterEvent(self, e):
        self._htgt = 1.0 if self.isEnabled() else 0.0
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._htgt = 0.0
        self.update()
        super().leaveEvent(e)

    def changeEvent(self, e):
        if not self.isEnabled():
            self._htgt = self._hover = 0.0
        self.update()
        super().changeEvent(e)

    def mousePressEvent(self, e):
        self._press = max(self._press, 0.55)
        self.update()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        self.update()

    def hitButton(self, pos):
        return QRectF(self.rect()).adjusted(self.M, self.M, -self.M, -self.M).contains(QPointF(pos))

    def paintEvent(self, _e):
        p = QPainter(self)
        r = QRectF(self.rect()).adjusted(self.M, self.M, -self.M, -self.M)
        paint_glow_button(p, r, self._eff_kind(), self.text(), enabled=self.isEnabled(),
                          hover=self._hover, press=self._press, t=self._t,
                          phase=self._phase, icon=self._icon, px=self._px,
                          rtl=self.layoutDirection() == Qt.RightToLeft, radius=self._radius)
        p.end()
