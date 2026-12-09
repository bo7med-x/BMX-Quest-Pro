import re
from PySide6.QtCore import (QSize, Qt)
from PySide6.QtGui import (QColor)
from PySide6.QtWidgets import (QGraphicsDropShadowEffect, QLabel, QPushButton)
from ui import icons
from ui.i18n import t


GOLD = "#FFB800"


CYAN = "#00E5FF"


PINK = "#FF6B9D"


VIOLET = "#7C5CFC"


GREEN = "#00FF7F"


RED = "#FF4757"


YELLOW = "#FFD93D"


BRAND_FONT = {"family": ""}


TONE_COL = {"ok": GREEN, "warn": YELLOW, "err": RED, "info": "#B3A0FF",
            "gold": GOLD, "cyan": CYAN, "": "#8C99B0", "muted": "#8C99B0"}


def lerp(a, b, t):
    return a + (b - a) * t


def repolish(w):
    w.style().unpolish(w)
    w.style().polish(w)


def glow(w, color=CYAN, blur=34, alpha=150, dy=0):
    e = QGraphicsDropShadowEffect(w)
    c = QColor(color)
    c.setAlpha(alpha)
    e.setColor(c)
    e.setBlurRadius(blur)
    e.setOffset(0, dy)
    w.setGraphicsEffect(e)
    return e


def mk_btn(text, obj="ghost", slot=None, icon=None, on_icon=None, size=16, cursor=True):
    b = QPushButton(text)
    b.setObjectName(obj)
    if icon:
        b.setIcon(icons.button_icon(obj, icon, on_icon, size))
        b.setIconSize(QSize(size, size))
    if cursor:
        b.setCursor(Qt.PointingHandCursor)
    if slot:
        b.clicked.connect(slot)
    return b


def mk_label(text, obj=None, wrap=False):
    lb = QLabel(text)
    if obj:
        lb.setObjectName(obj)
    lb.setWordWrap(wrap)
    return lb


def mask_proxy(p: str) -> str:
    return re.sub(r"//[^@/]*@", "//•••@", p or "")
