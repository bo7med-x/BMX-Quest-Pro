"""Dashboard panel: shows the account's current HypeSquad house and lets the user switch it."""
from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QAbstractButton, QHBoxLayout, QSizePolicy, QVBoxLayout, QWidget

from ui.hype_icons import SVG
from ui.i18n import t
from ui.services import hypesquad_set_coro, hypesquad_status_coro
from ui.theme import VIOLET, mk_btn, mk_label
from ui.widgets import Chip, mk_panel, section_title

# house id (Discord API) -> (icon key, accent color, i18n key)
HOUSES = {
    1: ("bravery", "#9C84EF", "hs_bravery"),
    2: ("brilliance", "#F47B67", "hs_brilliance"),
    3: ("balance", "#45DDC0", "hs_balance"),
}


class HouseCard(QAbstractButton):
    """Clickable card: big house icon, name, and a tag when it is the current house."""

    def __init__(self, house: int):
        super().__init__()
        self.house = house
        key, color, name_key = HOUSES[house]
        self._color = QColor(color)
        self._name_key = name_key
        self._svg = QSvgRenderer(QByteArray(SVG[key].encode("utf-8")))
        self._current = False
        self._hover = False
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)
        self.setMinimumSize(150, 146)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setFixedHeight(146)

    def sizeHint(self):
        return QSize(180, 146)

    def set_current(self, on: bool):
        self._current = bool(on)
        self.update()

    def retranslate(self):
        self.update()

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on = self.isEnabled()
        sel = self.isChecked()
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        path = QPainterPath()
        path.addRoundedRect(r, 14, 14)

        base = QColor(255, 255, 255, 10)
        if sel:
            g = QLinearGradient(r.topLeft(), r.bottomRight())
            c1, c2 = QColor(self._color), QColor(self._color)
            c1.setAlpha(58)
            c2.setAlpha(14)
            g.setColorAt(0.0, c1)
            g.setColorAt(1.0, c2)
            p.fillPath(path, QBrush(g))
        else:
            if self._hover and on:
                base = QColor(255, 255, 255, 20)
            p.fillPath(path, base)
        border = QColor(self._color)
        if sel:
            border.setAlpha(235)
            p.setPen(QPen(border, 2))
        elif self._current:
            border.setAlpha(150)
            p.setPen(QPen(border, 1.4))
        elif self._hover and on:
            border.setAlpha(110)
            p.setPen(QPen(border, 1.2))
        else:
            p.setPen(QPen(QColor(255, 255, 255, 28), 1))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)

        if not on:
            p.setOpacity(0.45)

        size = 68.0
        icon_rect = QRectF(r.center().x() - size / 2, r.top() + 12, size, size)
        self._svg.render(p, icon_rect)

        f = QFont(self.font())
        f.setPixelSize(14)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#FFFFFF") if (sel or self._hover) else QColor("#D5DCEB"))
        p.drawText(QRectF(r.left() + 6, r.top() + 82, r.width() - 12, 22), Qt.AlignCenter, t(self._name_key))

        if self._current:
            tag = t("hs_current")
            f2 = QFont(self.font())
            f2.setPixelSize(11)
            f2.setBold(True)
            p.setFont(f2)
            w = p.fontMetrics().horizontalAdvance(tag) + 16
            tr = QRectF(r.center().x() - w / 2, r.bottom() - 28, w, 18)
            tp = QPainterPath()
            tp.addRoundedRect(tr, 9, 9)
            bg = QColor(self._color)
            bg.setAlpha(46)
            p.fillPath(tp, bg)
            p.setPen(QPen(self._color, 1))
            p.drawPath(tp)
            p.setPen(self._color)
            p.drawText(tr, Qt.AlignCenter, tag)
        p.end()


class HypeSquadPanel(QWidget):
    """Whole panel (a styled frame inside). Use .frame to animate / add to layouts."""

    def __init__(self, account, win):
        super().__init__()
        self.account, self.win = account, win
        self._house = None            # None = unknown / loading, 0 = no badge, 1..3 = house
        self._busy = False
        self._gen = 0

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.frame = mk_panel(VIOLET)
        outer.addWidget(self.frame)
        lay = QVBoxLayout(self.frame)
        lay.setContentsMargins(22, 16, 22, 18)
        lay.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(10)
        head.addWidget(section_title("sparkles", t("hs_title"), VIOLET), 1)
        self.state = Chip(t("hs_checking"), "info", "clock")
        head.addWidget(self.state)
        lay.addLayout(head)

        self.hint = mk_label(t("hs_hint"), "muted", wrap=True)
        lay.addWidget(self.hint)

        row = QHBoxLayout()
        row.setSpacing(12)
        self.cards: dict[int, HouseCard] = {}
        for h in (1, 2, 3):
            c = HouseCard(h)
            c.clicked.connect(lambda _=False, hh=h: self._picked(hh))
            self.cards[h] = c
            row.addWidget(c, 1)
        lay.addLayout(row)

        bottom = QHBoxLayout()
        bottom.setSpacing(12)
        self.note = mk_label("", "muted", wrap=True)
        bottom.addWidget(self.note, 1)
        self.apply_btn = mk_btn(t("hs_apply"), "primary", self._apply, icon="check", size=16)
        bottom.addWidget(self.apply_btn, 0, Qt.AlignVCenter)
        lay.addLayout(bottom)

        self._sync()

    # ---- state ----
    def selected(self) -> int:
        for h, c in self.cards.items():
            if c.isChecked():
                return h
        return 0

    def _picked(self, house: int):
        for h, c in self.cards.items():
            c.setChecked(h == house and c.isChecked())
        self._sync()

    def _sync(self):
        known = self._house is not None
        for h, c in self.cards.items():
            c.setEnabled(known and not self._busy)
            c.set_current(known and self._house == h)
        sel = self.selected()
        self.apply_btn.setEnabled(known and not self._busy and sel in HOUSES and sel != self._house)
        if self._busy:
            return
        if not known:
            return
        if sel in HOUSES and sel == self._house:
            self.note.setText(t("hs_same"))
        elif sel in HOUSES:
            self.note.setText(t("hs_change_to", name=t(HOUSES[sel][2])))
        else:
            self.note.setText(t("hs_pick"))

    def _set_state(self, house):
        self._house = house
        if house in HOUSES:
            self.state.set(t("hs_has", name=t(HOUSES[house][2])), "ok", "check-circle")
        else:
            self.state.set(t("hs_none"), "warn", "alert")
        self._sync()

    # ---- actions ----
    def refresh(self):
        if self._busy:
            return
        self._gen += 1
        gen = self._gen
        self._house = None
        self.state.set(t("hs_checking"), "info", "clock")
        self._sync()
        self.win.bridge.submit(
            hypesquad_status_coro(self.account["token"], self.account["user_id"]),
            lambda res, exc, g=gen: self._status_done(g, res, exc))

    def _status_done(self, gen, res, exc):
        if gen != self._gen:
            return
        if exc or not isinstance(res, dict) or res.get("_error"):
            key = "err_unknown" if exc or not isinstance(res, dict) else res["_error"]
            self._house = None
            self.state.set(t("hs_unavailable"), "err", "x-circle")
            self.state.setToolTip(t(key))
            self.note.setText(t(key))
            self._sync()
            return
        self.state.setToolTip("")
        self.note.setText("")
        self._set_state(int(res.get("house") or 0))

    def _apply(self):
        house = self.selected()
        if self._busy or house not in HOUSES or house == self._house:
            return
        self._busy = True
        self._gen += 1
        self.state.set(t("hs_applying"), "info", "clock")
        self.note.setText("")
        self._sync()
        self.win.bridge.submit(
            hypesquad_set_coro(self.account["token"], self.account["user_id"], house),
            lambda res, exc, hh=house: self._applied(hh, res, exc))

    def _applied(self, house, res, exc):
        self._busy = False
        if exc or not isinstance(res, dict) or res.get("_error"):
            key = "err_unknown"
            if not exc and isinstance(res, dict):
                key = res.get("_error") or key
            self.win.toast.show_msg(t(key), "err", 4200)
            self._set_state(self._house if self._house is not None else 0)
            return
        for c in self.cards.values():
            c.setChecked(False)
        self._set_state(house)
        self.win.toast.show_msg(t("hs_done", name=t(HOUSES[house][2])), "ok", 3200)
