from PySide6.QtCore import QEasingCurve, QVariantAnimation, Qt
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from core.orbs import RISK_HOURS, fmt_orbs
from ui.i18n import t
from ui.theme import CYAN, GOLD, GREEN, PINK, RED, YELLOW, mk_label
from ui.widgets import Chip, GlowBar, mk_panel, section_title

MUTED = "#8C99B0"

_ROWS = (
    ("earned", "earned_n", "o_earned", GREEN, "o_tip_earned", False),
    ("available", "available_n", "o_available", GOLD, None, False),
    ("risk", "risk_n", "o_risk", YELLOW, None, True),
    ("lost", "lost_n", "o_lost", RED, "o_tip_lost", False),
    ("unsupported", "unsupported_n", "o_unsup", MUTED, None, True),
    ("selected", "selected_n", "o_selected", CYAN, None, True),
    ("after_selected", None, "o_after", PINK, None, "sel"),
)


class OrbsView(QWidget):
    def __init__(self, cols=1):
        super().__init__()
        self.cols = cols
        self._vis = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)

        top = QHBoxLayout()
        top.setSpacing(8)
        self.big = mk_label("0")
        self.big.setStyleSheet(f"font-size:30px; font-weight:800; color:{GOLD};")
        self.big.setLayoutDirection(Qt.LeftToRight)
        self.unit = mk_label(t("o_unit"), "muted")
        top.addWidget(self.big)
        top.addWidget(self.unit, 0, Qt.AlignBottom)
        top.addStretch()
        self.pct = Chip("0%", "gold", "star")
        top.addWidget(self.pct)
        lay.addLayout(top)

        self.bar = GlowBar(10, GOLD, PINK)
        lay.addWidget(self.bar)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)
        for c in range(cols):
            grid.setColumnStretch(c * 2, 1)
        self.grid = grid
        self._rows = {}
        for i, (key, ckey, lab, color, tip, hide) in enumerate(_ROWS):
            text = t(lab, h=RISK_HOURS) if key == "risk" else t(lab)
            name = mk_label(text, "muted", wrap=True)
            val = mk_label("0")
            val.setStyleSheet(f"color:{color}; font-weight:700;")
            val.setLayoutDirection(Qt.LeftToRight)
            val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            if tip:
                name.setToolTip(t(tip))
                val.setToolTip(t(tip))
            name.setParent(self)
            val.setParent(self)
            self._rows[key] = (name, val, ckey, hide)
        lay.addLayout(grid)

        self._v = 0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(650)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(lambda v: self.big.setText(fmt_orbs(round(float(v)))))
        self._reflow([k for k, (_n, _v, _c, h) in self._rows.items() if not h])

    def set_data(self, s):
        if not s:
            return
        n = int(s.get("earned", 0))
        if n != self._v:
            self._anim.stop()
            self._anim.setStartValue(float(self._v))
            self._anim.setEndValue(float(n))
            self._v = n
            self._anim.start()
        pct = float(s.get("pct", 0.0))
        self.pct.set(f"{int(round(pct * 100))}%")
        self.pct.setToolTip(t("o_pct"))
        self.bar.set_fraction(pct, 900)
        has_sel = s.get("selected_n", 0) > 0
        vis = []
        for key, (name, val, ckey, hide) in self._rows.items():
            v = int(s.get(key, 0))
            show = True
            if hide == "sel":
                show = has_sel
            elif hide and v <= 0:
                show = False
            if show:
                vis.append(key)
            txt = fmt_orbs(v)
            if ckey and s.get(ckey):
                txt += "  ·  " + t("o_quests", n=s[ckey])
            val.setText(txt)
        self._reflow(vis)

    def _reflow(self, vis):
        vis = tuple(vis)
        if vis == self._vis:
            return
        self._vis = vis
        while self.grid.count():
            self.grid.takeAt(0)
        for key, (name, val, _c, _h) in self._rows.items():
            on = key in vis
            name.setVisible(on)
            val.setVisible(on)
        for i, key in enumerate(vis):
            name, val = self._rows[key][0], self._rows[key][1]
            r, c = divmod(i, self.cols)
            self.grid.addWidget(name, r, c * 2)
            self.grid.addWidget(val, r, c * 2 + 1)


def make_orbs_panel(title=None, cols=1):
    panel = mk_panel(GOLD)
    lay = QVBoxLayout(panel)
    lay.setContentsMargins(14, 12, 14, 14)
    lay.setSpacing(8)
    lay.addWidget(section_title("sparkles", title or t("o_title"), GOLD))
    panel.orbs = OrbsView(cols)
    lay.addWidget(panel.orbs)
    return panel
