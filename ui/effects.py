import math
import random
from PySide6.QtCore import (QAbstractAnimation, QEasingCurve, QEvent, QObject, QPointF, QRectF, QTimer, QVariantAnimation, Qt)
from PySide6.QtGui import (QBrush, QColor, QLinearGradient, QPainter, QPainterPath, QRadialGradient)
from PySide6.QtWidgets import (QAbstractButton, QGraphicsEffect, QPushButton, QStackedWidget, QWidget)
from ui.sfx import sfx


class RevealEffect(QGraphicsEffect):
    def __init__(self, dy=14):
        super().__init__()
        self._p = 0.0
        self._dy = dy

    def set_progress(self, p):
        self._p = p
        self.update()

    def boundingRectFor(self, rect):
        return rect.adjusted(0, 0, 0, self._dy)

    def draw(self, painter):
        if self._p >= 0.999:
            self.drawSource(painter)
            return
        painter.save()
        painter.setOpacity(painter.opacity() * max(0.0, self._p))
        painter.translate(0, (1.0 - self._p) * self._dy)
        self.drawSource(painter)
        painter.restore()


def _drop_effect(w, eff):
    try:
        if w.graphicsEffect() is eff:
            w.setGraphicsEffect(None)
    except RuntimeError:
        pass


def settle(w, include_self=True):
    """Finish every running reveal/hide animation on w and its children right now,
    so rapid clicking never leaves half-transparent or missing widgets behind."""
    try:
        items = ([w] if include_self else []) + w.findChildren(QWidget)
        for x in items:
            eff = x.graphicsEffect()
            if not isinstance(eff, RevealEffect):
                continue
            for name in ("_reveal_anim", "_hide_anim"):
                a = getattr(x, name, None)
                if a is not None:
                    try:
                        a.stop()
                    except RuntimeError:
                        pass
            x.setGraphicsEffect(None)
    except RuntimeError:
        pass


def _has_reveal(w):
    p = w
    while p is not None:
        if isinstance(p.graphicsEffect(), RevealEffect):
            return True
        p = p.parentWidget()
    for c in w.findChildren(QWidget):
        if c.graphicsEffect() is not None:
            return True
    return False


def reveal(w, delay=0, dur=300, dy=10):
    cur = w.graphicsEffect()
    if cur is not None and not isinstance(cur, RevealEffect):
        return
    old = getattr(w, "_reveal_anim", None)
    if old is not None:
        try:
            old.stop()
        except RuntimeError:
            pass
        if isinstance(cur, RevealEffect):
            _drop_effect(w, cur)
    settle(w, include_self=False)       # stale child effects from a previous (interrupted) reveal
    if _has_reveal(w):
        return
    eff = RevealEffect(dy)
    w.setGraphicsEffect(eff)
    eff.set_progress(0.0)
    a = QVariantAnimation(eff)
    a.setDuration(dur)
    a.setStartValue(0.0)
    a.setEndValue(1.0)
    a.setEasingCurve(QEasingCurve.OutQuint)

    def _step(v):
        try:
            eff.set_progress(float(v))
        except RuntimeError:
            pass

    def _fin():
        QTimer.singleShot(0, lambda: _drop_effect(w, eff))

    def _go():
        try:
            if w.graphicsEffect() is eff:
                a.start()
        except RuntimeError:
            pass

    def _failsafe():
        try:
            if w.graphicsEffect() is eff:
                w.setGraphicsEffect(None)
        except RuntimeError:
            pass

    a.valueChanged.connect(_step)
    a.finished.connect(_fin)
    w._reveal_anim = a
    QTimer.singleShot(max(0, delay), w, _go)
    QTimer.singleShot(max(0, delay) + dur + 250, w, _failsafe)


def cascade(widgets, start=0, step=55, dur=360):
    for i, w in enumerate(widgets):
        if w is not None:
            reveal(w, start + min(i, 9) * step, dur)


def hide_anim(w, dur=260, dy=16, done=None):
    """Reverse of reveal(): fade the widget out while it slides down, then call done()."""
    cur = w.graphicsEffect()
    if cur is not None and not isinstance(cur, RevealEffect):
        if done:
            done()
        return
    eff = RevealEffect(dy)
    w.setGraphicsEffect(eff)
    eff.set_progress(1.0)
    a = QVariantAnimation(eff)
    a.setDuration(dur)
    a.setStartValue(1.0)
    a.setEndValue(0.0)
    a.setEasingCurve(QEasingCurve.InCubic)

    def _step(v):
        try:
            eff.set_progress(float(v))
        except RuntimeError:
            pass

    def _fin():
        if done:
            done()

    a.valueChanged.connect(_step)
    a.finished.connect(_fin)
    w._hide_anim = a
    a.start()


class FadeStack(QStackedWidget):
    def fade_to(self, w, drop_old=True):
        old = self.currentWidget()
        self.addWidget(w)
        self.setCurrentWidget(w)
        if hasattr(w, "play_in"):
            w.play_in()
        else:
            reveal(w, 0, 380)
        if old is not None and drop_old:
            settle(old)
            self.removeWidget(old)
            old.deleteLater()


_FX_RADIUS = {"winBtn": 9, "winClose": 9, "cardDel": 9, "eye": 11, "primary": 12, "stop": 12,
              "choice": 12, "langCard": 14, "nav": 12, "ghost": 11, "ghostDanger": 11}


_FX_TINT = {"stop": (255, 255, 255), "primary": (255, 255, 255),
            "ghostDanger": (255, 130, 140), "winClose": (255, 255, 255), "cardDel": (255, 120, 135),
            "ghost": (140, 240, 255), "eye": (140, 240, 255)}


_FX_SWEEP = ("primary", "stop", "ghost", "ghostDanger")
_FX_SWEEP_A = {"primary": 105, "stop": 85, "ghost": 42, "ghostDanger": 42}


class _FxOverlay(QWidget):
    def __init__(self, btn):
        super().__init__(btn)
        self.btn = btn
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_NoSystemBackground)
        name = btn.objectName()
        self.tint = _FX_TINT.get(name, (255, 214, 120))
        self.rad = _FX_RADIUS.get(name, 12)
        self.sweep_on = name in _FX_SWEEP
        self.sweep_a = _FX_SWEEP_A.get(name, 85)
        self.origin = QPointF()
        self.r = 0.0
        self.a = 0.0
        self.press = 0.0
        self.sw = -1.0
        self._max_r = 0.0

        self.a_ripple = QVariantAnimation(self)
        self.a_ripple.setDuration(560)
        self.a_ripple.setStartValue(0.0)
        self.a_ripple.setEndValue(1.0)
        self.a_ripple.setEasingCurve(QEasingCurve.OutCubic)
        self.a_ripple.valueChanged.connect(self._ripple)

        self.a_press = QVariantAnimation(self)
        self.a_press.setEasingCurve(QEasingCurve.OutQuad)
        self.a_press.valueChanged.connect(self._press)

        self.a_sweep = QVariantAnimation(self)
        self.a_sweep.setDuration(760)
        self.a_sweep.setStartValue(0.0)
        self.a_sweep.setEndValue(1.0)
        self.a_sweep.setEasingCurve(QEasingCurve.InOutCubic)
        self.a_sweep.valueChanged.connect(self._sweep)
        self.a_sweep.finished.connect(self._sweep_done)

        self.setGeometry(btn.rect())
        self.show()
        self.raise_()

    def _ripple(self, v):
        v = float(v)
        self.r = self._max_r * v
        self.a = 1.0 - v
        self.update()

    def _press(self, v):
        self.press = float(v)
        self.update()

    def _sweep(self, v):
        self.sw = float(v)
        self.update()

    def _sweep_done(self):
        self.sw = -1.0
        self.update()

    def on_press(self, pos):
        self.raise_()
        self.origin = QPointF(pos)
        w, h = self.width(), self.height()
        self._max_r = math.hypot(max(pos.x(), w - pos.x()), max(pos.y(), h - pos.y())) * 1.05
        self.a_ripple.stop()
        self.a_ripple.start()
        self.a_press.stop()
        self.a_press.setDuration(130)
        self.a_press.setStartValue(self.press)
        self.a_press.setEndValue(1.0)
        self.a_press.start()

    def on_release(self):
        self.a_press.stop()
        self.a_press.setStartValue(self.press)
        self.a_press.setEndValue(0.0)
        self.a_press.setDuration(260)
        self.a_press.start()

    def on_hover(self):
        if self.sweep_on and self.a_sweep.state() != QAbstractAnimation.Running:
            self.a_sweep.start()

    def paintEvent(self, _e):
        if self.press <= 0.001 and self.a <= 0.001 and self.sw < 0:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        rad = min(self.rad, r.height() / 2)
        path = QPainterPath()
        path.addRoundedRect(r, rad, rad)
        p.setClipPath(path)

        if self.press > 0.001:
            p.fillPath(path, QColor(0, 0, 0, int(58 * self.press)))

        if self.sw >= 0:
            w = r.width()
            x = -w * 0.35 + (w * 1.7) * self.sw
            g = QLinearGradient(x, 0, x + w * 0.35, r.height())
            g.setColorAt(0, QColor(255, 255, 255, 0))
            g.setColorAt(0.5, QColor(255, 255, 255, self.sweep_a))
            g.setColorAt(1, QColor(255, 255, 255, 0))
            p.fillRect(r, QBrush(g))

        if self.a > 0.001:
            tr, tg, tb = self.tint
            g = QRadialGradient(self.origin, max(self.r, 1.0))
            g.setColorAt(0.0, QColor(tr, tg, tb, int(30 * self.a)))
            g.setColorAt(0.75, QColor(tr, tg, tb, int(110 * self.a)))
            g.setColorAt(1.0, QColor(tr, tg, tb, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(QBrush(g))
            p.drawEllipse(self.origin, self.r, self.r)


class ButtonFX(QObject):

    def __init__(self, parent=None):
        super().__init__(parent)
        self._shiny: list = []
        self._idle_t = QTimer(self)
        self._idle_t.setInterval(1900)
        self._idle_t.timeout.connect(self._idle)
        self._idle_t.start()

    def _idle(self):
        alive, ready = [], []
        for b in self._shiny:
            try:
                if not b.isVisible():
                    alive.append(b)
                    continue
                alive.append(b)
                fx = getattr(b, "_fx", None)
                if b.isEnabled() and fx is not None and fx.a_sweep.state() != QAbstractAnimation.Running \
                        and b.window().isActiveWindow():
                    ready.append(b)
            except RuntimeError:
                continue
        self._shiny = alive
        for b in random.sample(ready, min(len(ready), 2)):
            b._fx.on_hover()

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.MouseButtonPress and isinstance(obj, QAbstractButton) \
                and ev.button() == Qt.LeftButton and obj.isEnabled():
            if type(obj).__name__ == "Toggle":
                sfx.play("toggle_off" if obj.isChecked() else "toggle_on")
            else:
                sfx.play("click")
        if not isinstance(obj, QPushButton):
            return False
        tp = ev.type()
        if tp == QEvent.Show:
            if obj.objectName() in _FX_SWEEP and obj not in self._shiny:
                self._fx(obj)
                self._shiny.append(obj)
        elif tp == QEvent.MouseButtonPress:
            if ev.button() == Qt.LeftButton and obj.isEnabled():
                self._fx(obj).on_press(ev.position())
        elif tp == QEvent.MouseButtonRelease or tp == QEvent.Leave:
            fx = getattr(obj, "_fx", None)
            if fx is not None:
                fx.on_release()
        elif tp == QEvent.Enter:
            if obj.isEnabled():
                self._fx(obj).on_hover()
        elif tp == QEvent.Resize:
            fx = getattr(obj, "_fx", None)
            if fx is not None:
                fx.setGeometry(obj.rect())
        return False

    @staticmethod
    def _fx(btn):
        fx = getattr(btn, "_fx", None)
        if fx is None:
            fx = _FxOverlay(btn)
            btn._fx = fx
        return fx


class StrayWindowGuard(QObject):

    def __init__(self, main):
        super().__init__(main)
        self._main = main

    def eventFilter(self, obj, ev):
        if ev.type() == QEvent.Show and isinstance(obj, QWidget) and obj.isWindow() \
                and obj is not self._main:
            kind = obj.windowFlags() & Qt.WindowType_Mask
            if kind == Qt.Window and not obj.testAttribute(Qt.WA_DontShowOnScreen):
                import sys
                print(f"[guard] hid stray window: {type(obj).__name__} "
                      f"name={obj.objectName()!r} size={obj.width()}x{obj.height()}", file=sys.stderr)
                obj.hide()
                return True
        return False
