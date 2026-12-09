from PySide6.QtCore import Qt
from PySide6.QtWidgets import QVBoxLayout, QWidget
from ui.effects import cascade
from ui.hypesquad_panel import HypeSquadPanel
from ui.i18n import t
from ui.theme import mk_btn
from ui.widgets import page_header


class HypeSquadPage(QWidget):
    def __init__(self, account, win):
        super().__init__()
        self.win, self.account = win, account
        self._loaded = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(14)

        self.refresh_btn = mk_btn(t("refresh"), "ghost", self.refresh, icon="refresh")
        self.header = page_header(t("hs_page_title"), account["username"], [self.refresh_btn])
        lay.addWidget(self.header)

        self.hype = HypeSquadPanel(account, win)
        lay.addWidget(self.hype)
        lay.addStretch(1)

    def showEvent(self, e):
        super().showEvent(e)
        if not self._loaded:
            self._loaded = True
            self.hype.refresh()

    def refresh(self):
        self._loaded = True
        self.hype.refresh()

    def play_in(self):
        cascade([self.header, self.hype.frame], 0, 90)
