import time

from PySide6.QtCore import (QAbstractAnimation, QEasingCurve, QPoint, QPropertyAnimation, QTimer, Qt)
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QDialog, QFrame, QHBoxLayout, QHeaderView, QLineEdit,
                               QSizePolicy, QTableWidget, QTableWidgetItem, QVBoxLayout)
from core.orbs import fmt_orbs, quest_orbs
from ui.i18n import L, t
from ui.services import clear_history_coro, load_history
from ui.theme import GOLD, GREEN, glow, mk_btn, mk_label
from ui.widgets import Chip, IconBadge

HISTORY_QSS = """
QLineEdit#histSearch {
    padding: 10px 16px;
    border-radius: 12px;
    background: rgba(0, 0, 0, 0.38);
    border: 1px solid rgba(255, 255, 255, 0.12);
    font-family: "Cairo", "Tajawal", "Segoe UI", "Noto Sans Arabic", sans-serif;
    font-size: 14px;
    selection-background-color: #F6B73C;
    selection-color: #111111;
}
QLineEdit#histSearch:hover { border: 1px solid rgba(255, 255, 255, 0.24); }
QLineEdit#histSearch:focus {
    border: 1px solid #38D6F0;
    background: rgba(56, 214, 240, 0.07);
}
QTableWidget#histTable {
    background: rgba(3, 4, 10, 0.45);
    border: 1px solid rgba(255, 255, 255, 0.08);
    border-radius: 12px;
    padding: 4px;
    alternate-background-color: rgba(255, 255, 255, 0.028);
    selection-background-color: transparent;
    font-size: 14px;
}
QTableWidget#histTable::item {
    padding: 4px 12px;
    border: none;
    border-radius: 8px;
    color: #E9EEF8;
}
QTableWidget#histTable::item:hover    { background: rgba(56, 214, 240, 0.09); }
QTableWidget#histTable::item:selected {
    background: rgba(246, 183, 60, 0.20);
    color: #FFFFFF;
}
QTableWidget#histTable QHeaderView { background: transparent; border: none; }
QTableWidget#histTable QHeaderView::section {
    background: rgba(246, 183, 60, 0.07);
    color: #F6B73C;
    font-size: 13px;
    font-weight: 800;
    padding: 9px 12px;
    border: none;
    border-bottom: 1px solid rgba(246, 183, 60, 0.35);
}
QTableWidget#histTable QScrollBar:vertical { width: 8px; margin: 4px 2px; background: transparent; }
QTableWidget#histTable QScrollBar::handle:vertical {
    background: rgba(255, 255, 255, 0.18); border-radius: 3px; min-height: 34px;
}
QTableWidget#histTable QScrollBar::handle:vertical:hover { background: rgba(246, 183, 60, 0.75); }
QTableWidget#histTable QScrollBar::add-line:vertical,
QTableWidget#histTable QScrollBar::sub-line:vertical,
QTableWidget#histTable QScrollBar::add-page:vertical,
QTableWidget#histTable QScrollBar::sub-page:vertical { background: none; border: none; height: 0; }
"""

LRM = "\u200e"


def _is_latin(txt):
    for ch in txt:
        if ch.isalpha():
            return ch.isascii() or "\u00c0" <= ch <= "\u024f"
    return False


def _cell(txt, color=None, center=False):
    txt = txt or "—"
    it = QTableWidgetItem((LRM + txt) if _is_latin(txt) else txt)
    it.setToolTip(txt)
    if center:
        al = Qt.AlignCenter
    else:
        al = (Qt.AlignRight if L() == "ar" else Qt.AlignLeft) | Qt.AlignVCenter
    it.setTextAlignment(int(al))
    if color:
        it.setForeground(QColor(color))
    return it


def _fmt_date(ms):
    if not ms:
        return "—"
    try:
        return time.strftime("%Y-%m-%d  %H:%M", time.localtime(ms / 1000.0))
    except (OverflowError, OSError, ValueError):
        return "—"


class HistoryDialog(QDialog):
    def __init__(self, win, account):
        super().__init__(win)
        self.win, self.account = win, account
        self._rows: list[dict] = []
        self._shown = False
        self._armed = False
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setModal(True)
        self.setStyleSheet(HISTORY_QSS)
        pw = win.width() if win else 1000
        self.setFixedSize(max(760, min(980, pw - 40)), 620)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        card = QFrame()
        card.setObjectName("dialogCard")
        glow(card, GOLD, 46, 110)
        root.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(26, 22, 26, 20)
        lay.setSpacing(11)

        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(IconBadge("clock", GOLD, 38, 19))
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(mk_label(t("hist_title"), "h2"))
        col.addWidget(mk_label(account.get("username", ""), "muted"))
        head.addLayout(col, 1)
        self.orbs_chip = Chip("", "gold", "star")
        self.orbs_chip.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
        head.addWidget(self.orbs_chip)
        self.count = Chip("", "ok", "check-circle")
        self.count.setSizePolicy(QSizePolicy.Minimum, QSizePolicy.Fixed)
        head.addWidget(self.count)
        lay.addLayout(head)

        self.search = QLineEdit()
        self.search.setObjectName("histSearch")
        self.search.setMinimumHeight(42)
        self.search.setPlaceholderText(t("hist_search"))
        self.search.setClearButtonEnabled(True)
        self._deb = QTimer(self)
        self._deb.setSingleShot(True)
        self._deb.setInterval(120)
        self._deb.timeout.connect(self._fill)
        self.search.textChanged.connect(lambda _t: self._deb.start())
        lay.addWidget(self.search)

        self.table = QTableWidget(0, 5)
        self.table.setObjectName("histTable")
        self.table.setHorizontalHeaderLabels([t("hist_col_name"), t("d_game"), t("d_type"),
                                              t("d_reward"), t("d_completed")])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(40)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.setWordWrap(False)
        self.table.setTextElideMode(Qt.ElideRight)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.table.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        hh = self.table.horizontalHeader()
        hh.setSectionsClickable(False)
        hh.setHighlightSections(False)
        hh.setStretchLastSection(False)
        hh.setMinimumSectionSize(70)
        hh.setDefaultAlignment(Qt.AlignCenter)
        for c in (0, 1):
            hh.setSectionResizeMode(c, QHeaderView.Stretch)
        for c, w in ((2, 100), (3, 130), (4, 150)):
            hh.setSectionResizeMode(c, QHeaderView.Fixed)
            self.table.setColumnWidth(c, w)
        lay.addWidget(self.table, 1)

        self.empty = mk_label(t("hist_empty"), "muted", wrap=True)
        self.empty.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.empty, 1)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        self.b_clear = mk_btn(t("hist_clear"), "ghostDanger", self._clear, icon="trash", size=14)
        btns.addWidget(self.b_clear)
        self._arm_timer = QTimer(self)
        self._arm_timer.setSingleShot(True)
        self._arm_timer.setInterval(3000)
        self._arm_timer.timeout.connect(self._disarm)
        btns.addStretch()
        btns.addWidget(mk_btn(t("close"), "primary", self.accept, icon="check", size=15))
        lay.addLayout(btns)

        self._set_empty(True)
        win.bridge.submit(load_history(account["user_id"]), self._loaded)

    def showEvent(self, e):
        super().showEvent(e)
        if self._shown:
            return
        self._shown = True
        end = self.pos()
        self.setWindowOpacity(0.0)
        a1 = QPropertyAnimation(self, b"windowOpacity", self)
        a1.setDuration(240)
        a1.setStartValue(0.0)
        a1.setEndValue(1.0)
        a2 = QPropertyAnimation(self, b"pos", self)
        a2.setDuration(380)
        a2.setStartValue(QPoint(end.x(), end.y() + 24))
        a2.setEndValue(end)
        a2.setEasingCurve(QEasingCurve.OutBack)
        a1.start(QAbstractAnimation.DeleteWhenStopped)
        a2.start(QAbstractAnimation.DeleteWhenStopped)

    def _loaded(self, res, exc):
        self._rows = [] if exc or not res else list(res)
        self._fill()

    def _set_empty(self, on):
        self.empty.setVisible(on)
        self.table.setVisible(not on)
        self.b_clear.setEnabled(bool(self._rows))

    def _fill(self):
        q = self.search.text().strip().lower()
        rows = [r for r in self._rows
                if not q or q in f"{r['name']} {r['game']} {r['publisher']} {r['reward']}".lower()]
        self.orbs_chip.set(t("o_total_chip", n=fmt_orbs(sum(quest_orbs(r) for r in self._rows))))
        self.orbs_chip.setMinimumWidth(self.orbs_chip.layout().sizeHint().width())
        self.count.set(t("hist_count", n=len(self._rows)))
        self.count.setMinimumWidth(self.count.layout().sizeHint().width())
        if not rows:
            self.empty.setText(t("hist_empty") if not self._rows else t("lib_none_match"))
            self._set_empty(True)
            return
        self._set_empty(False)
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(0)
        for r in rows:
            i = self.table.rowCount()
            self.table.insertRow(i)
            ty = r["type"]
            label = t("ty_" + ty) if ty else "—"
            if label == "ty_" + ty:
                label = ty
            cells = (_cell(r["name"]), _cell(r["game"]), _cell(label, center=True),
                     _cell(r["reward"]), _cell(_fmt_date(r["completed_ms"]), GREEN, center=True))
            for c, it in enumerate(cells):
                self.table.setItem(i, c, it)
        self.table.setUpdatesEnabled(True)
        self.table.scrollToTop()

    def _disarm(self):
        self._armed = False
        self._arm_timer.stop()
        self.b_clear.setText(t("hist_clear"))

    def _clear(self):
        if not self._armed:
            self._armed = True
            self.b_clear.setText(t("hist_confirm"))
            self._arm_timer.start()
            return
        self._disarm()
        self.win.bridge.submit(clear_history_coro(self.account["user_id"]), self._cleared)

    def _cleared(self, ok, _exc):
        if ok:
            self._rows = []
            self._fill()
            self.win.toast.show_msg(t("hist_cleared"), "success", 2200)
        else:
            self.win.toast.show_msg(t("err_unknown"), "error", 3200)
