"""Animated frameless dialogs: smooth open/close, plus a reusable confirmation dialog."""
from PySide6.QtCore import (QAbstractAnimation, QEasingCurve, QParallelAnimationGroup, QPoint,
                            QPropertyAnimation, QRectF, Qt)
from PySide6.QtGui import QColor, QPainter, QPainterPath
from PySide6.QtWidgets import QDialog, QFrame, QHBoxLayout, QVBoxLayout

from ui.i18n import t
from ui.sfx import sfx
from ui.theme import GOLD, RED, glow, mk_btn, mk_label
from ui.widgets import IconBadge


class AnimatedDialog(QDialog):
    """Fade + slide on open, fade + slide on close. Subclasses just build their UI."""

    IN_MS, OUT_MS, RISE = 380, 170, 26

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setModal(True)
        self._shown = False
        self._closing = False
        self._grp = None
        self._glow_color = GOLD

    def _run(self, op0, op1, p0, p1, ms, curve, on_done=None):
        if self._grp is not None:
            self._grp.stop()
        a1 = QPropertyAnimation(self, b"windowOpacity", self)
        a1.setDuration(ms)
        a1.setStartValue(op0)
        a1.setEndValue(op1)
        a1.setEasingCurve(QEasingCurve.OutCubic)
        a2 = QPropertyAnimation(self, b"pos", self)
        a2.setDuration(ms)
        a2.setStartValue(p0)
        a2.setEndValue(p1)
        a2.setEasingCurve(curve)
        g = QParallelAnimationGroup(self)
        g.addAnimation(a1)
        g.addAnimation(a2)
        if on_done:
            g.finished.connect(on_done)
        self._grp = g
        g.start()

    def showEvent(self, e):
        super().showEvent(e)
        if self._shown:
            return
        self._shown = True
        sfx.play("open")
        end = self.pos()
        self.move(end.x(), end.y() + self.RISE)
        self.setWindowOpacity(0.0)
        self._run(0.0, 1.0, QPoint(end.x(), end.y() + self.RISE), end, self.IN_MS, QEasingCurve.OutBack)

    def done(self, result):
        if self._closing or not self.isVisible():
            super().done(result)
            return
        self._closing = True
        cur = self.pos()
        self._run(self.windowOpacity(), 0.0, cur, QPoint(cur.x(), cur.y() + 12), self.OUT_MS,
                  QEasingCurve.InCubic, lambda: QDialog.done(self, result))

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        card = QRectF(self.rect()).adjusted(14, 14, -14, -14)
        col = QColor(self._glow_color)
        for i in range(14, 0, -1):
            g = QPainterPath()
            g.addRoundedRect(card.adjusted(-i, -i, i, i), 18 + i, 18 + i)
            col.setAlpha(int(15 * (1 - i / 15.0)))
            p.fillPath(g, col)
        p.end()

    def fit_height(self, width, min_h=0):
        self.setFixedWidth(width)
        lay = self.layout()
        lay.activate()
        h = lay.totalHeightForWidth(width) if lay.hasHeightForWidth() else lay.sizeHint().height()
        self.setFixedHeight(max(min_h, h + 6))

    def card_layout(self, glow_color=GOLD, margins=(26, 22, 26, 20), spacing=12):
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        card = QFrame()
        card.setObjectName("dialogCard")
        self._glow_color = glow_color
        root.addWidget(card)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(*margins)
        lay.setSpacing(spacing)
        return lay


class ConfirmDialog(AnimatedDialog):
    """Yes/No dialog for destructive actions. Cancel is the default so Enter never deletes."""

    def __init__(self, parent, title, body, confirm_text, icon="trash", color=RED,
                 width=480, fit=False):
        super().__init__(parent)
        self.setFixedSize(width, 236)
        self._fit_width = width if fit else None
        lay = self.card_layout(color)

        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(IconBadge(icon, color, 40, 20), 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(4)
        col.addWidget(mk_label(title, "h2"))
        col.addWidget(mk_label(body, "muted", wrap=True))
        head.addLayout(col, 1)
        lay.addLayout(head)
        lay.addStretch()

        btns = QHBoxLayout()
        btns.setSpacing(10)
        btns.addStretch()
        self.cancel = mk_btn(t("cancel"), "ghost", self.reject, icon="x", size=15)
        self.ok = mk_btn(confirm_text, "stop", self.accept, icon=icon, size=16)
        btns.addWidget(self.cancel)
        btns.addWidget(self.ok)
        lay.addLayout(btns)
        self.cancel.setDefault(True)
        self.cancel.setFocus()
        if self._fit_width:
            self.fit_height(self._fit_width, 236)
