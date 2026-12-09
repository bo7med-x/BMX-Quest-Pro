"""First-run language picker.

The choice is stored in a small file next to the app (the database is not open yet),
then synced into the `console_language` setting (see services.load_lang).
"""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QHBoxLayout, QVBoxLayout

from core.config import BASE_DIR
from ui.animdialog import AnimatedDialog
from ui.i18n import _lang, apply_direction
from ui.theme import GOLD, mk_btn, mk_label
from ui.widgets import IconBadge

_FILE = "language.pref"


def _path():
    return BASE_DIR / _FILE


def saved_lang() -> str | None:
    try:
        v = _path().read_text(encoding="utf-8").strip()
        return v if v in ("ar", "en") else None
    except OSError:
        return None


def save_pref(code: str) -> None:
    try:
        _path().write_text(code, encoding="utf-8")
    except OSError:
        pass


class LanguageDialog(AnimatedDialog):

    def __init__(self):
        super().__init__(None)
        self.setFixedSize(480, 250)
        self.code = None
        lay = self.card_layout(GOLD)

        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(IconBadge("globe", GOLD, 38, 19), 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(mk_label("اختار اللغة  ·  Choose language", "h2"))
        col.addWidget(mk_label("تقدر تغيّرها بعدين من الإعدادات  ·  You can change it later in Settings", "muted", wrap=True))
        head.addLayout(col, 1)
        lay.addLayout(head)
        lay.addStretch()

        row = QHBoxLayout()
        row.setSpacing(12)
        b_ar = mk_btn("العربية", "primary", lambda: self._pick("ar"), size=16)
        b_en = mk_btn("English", "primary", lambda: self._pick("en"), size=16)
        for b in (b_ar, b_en):
            b.setMinimumHeight(48)
            row.addWidget(b, 1)
        lay.addLayout(row)

    def _pick(self, code: str):
        self.code = code
        self.accept()


def ensure_language(app: QApplication) -> bool:
    code = saved_lang()
    if code is None:
        dlg = LanguageDialog()
        if dlg.exec() != LanguageDialog.Accepted or dlg.code not in ("ar", "en"):
            return False
        code = dlg.code
        save_pref(code)
    _lang["code"] = code
    apply_direction()
    return True
