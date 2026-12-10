"""Popup shown while the anti-ban cooldown holds the run, so it never looks frozen."""
from PySide6.QtCore import Qt

from core.safety import fmt_wait
from ui.animdialog import AnimatedDialog
from ui.i18n import t
from ui.theme import YELLOW, mk_btn, mk_label
from ui.widgets import IconBadge


class CooldownDialog(AnimatedDialog):
    def __init__(self, parent, on_stop, limited=False, on_settings=None):
        super().__init__(parent)
        self.setModal(False)          # the run and the app keep working behind it
        lay = self.card_layout(YELLOW)
        lay.addWidget(IconBadge("clock", YELLOW, 44, 22), 0, Qt.AlignHCenter)
        title = mk_label(t("rl_title" if limited else "cd_title"), "h2", wrap=True)
        title.setAlignment(Qt.AlignCenter)
        lay.addWidget(title)
        self.time_lb = mk_label("0:00")
        self.time_lb.setAlignment(Qt.AlignCenter)
        self.time_lb.setLayoutDirection(Qt.LeftToRight)
        self.time_lb.setStyleSheet(f"color:{YELLOW}; font-size:44px; font-weight:800;")
        lay.addWidget(self.time_lb)
        body = mk_label(t("rl_body" if limited else "cd_body"), "muted", wrap=True)
        body.setAlignment(Qt.AlignCenter)
        lay.addWidget(body)
        extra = []
        if on_settings and not limited:        # Discord's own 429 wait can't be changed
            hint = mk_label(t("cd_hint"), "h3", wrap=True)
            hint.setAlignment(Qt.AlignCenter)
            lay.addWidget(hint)
            extra = [mk_btn(t("cd_settings"), "ghost", lambda: (self.accept(), on_settings()),
                            icon="sliders", size=15)]
        ok = mk_btn(t("cd_ok"), "primary", self.accept, icon="check", size=15)
        stop = mk_btn(t("cd_stop"), "stop", lambda: (on_stop(), self.reject()), icon="stop", size=15)
        row = self._row(stop, *extra, ok)
        lay.addLayout(row)
        ok.setDefault(True)
        self.fit_height(620)

    @staticmethod
    def _row(*buttons):
        from PySide6.QtWidgets import QHBoxLayout
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addStretch()
        for b in buttons:
            row.addWidget(b)
        row.addStretch()
        return row

    def set_left(self, seconds):
        self.time_lb.setText(fmt_wait(seconds))
