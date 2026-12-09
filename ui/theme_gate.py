"""First-run theme picker: shown right after the language picker.

The choice is stored in a small file next to the app (the database is not open yet),
then synced into the `background` setting (see services.load_prefs). Changeable later in Settings.
"""
from __future__ import annotations

from PySide6.QtWidgets import QApplication, QButtonGroup, QGridLayout, QHBoxLayout, QVBoxLayout

from core.config import BASE_DIR
from ui.animdialog import AnimatedDialog
from ui.i18n import t
from ui.theme import GOLD, mk_btn, mk_label
from ui.widgets import BACKGROUNDS, DEFAULT_BG, BgCard, IconBadge

_FILE = "theme.pref"


def _path():
    return BASE_DIR / _FILE


def saved_theme() -> str | None:
    try:
        v = _path().read_text(encoding="utf-8").strip()
        return v if v in BACKGROUNDS else None
    except OSError:
        return None


def save_pref(bg_id: str) -> None:
    try:
        _path().write_text(bg_id, encoding="utf-8")
    except OSError:
        pass


class ThemeDialog(AnimatedDialog):
    def __init__(self):
        super().__init__(None)
        self.setFixedSize(780, 500)
        self.choice = DEFAULT_BG
        lay = self.card_layout(GOLD)

        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(IconBadge("sparkles", GOLD, 38, 19))
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(mk_label(t("th_title"), "h2"))
        col.addWidget(mk_label(t("th_sub"), "muted", wrap=True))
        head.addLayout(col, 1)
        lay.addLayout(head)

        grid = QGridLayout()
        grid.setSpacing(12)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        for i, bid in enumerate(BACKGROUNDS):
            card = BgCard(bid, t("bg_" + bid))
            card.setFixedHeight(132)
            card.setChecked(bid == self.choice)
            card.clicked.connect(lambda _=False, b=bid: self._pick(b))
            self.group.addButton(card)
            grid.addWidget(card, i // 3, i % 3)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        lay.addLayout(grid)
        lay.addStretch()

        row = QHBoxLayout()
        row.addStretch()
        ok = mk_btn(t("th_continue"), "primary", self.accept, icon="check", size=16)
        ok.setMinimumHeight(44)
        ok.setMinimumWidth(160)
        row.addWidget(ok)
        lay.addLayout(row)
        ok.setDefault(True)

    def _pick(self, bid):
        self.choice = bid


def ensure_theme(app: QApplication) -> None:
    """Asks once. Closing the dialog keeps the default theme."""
    if saved_theme() is not None:
        return
    dlg = ThemeDialog()
    dlg.exec()
    save_pref(dlg.choice if dlg.choice in BACKGROUNDS else DEFAULT_BG)
