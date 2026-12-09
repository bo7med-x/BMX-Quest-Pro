from PySide6.QtCore import (QUrl, Qt, Signal)
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QLabel, QVBoxLayout, QWidget)
from ui.effects import cascade
from ui.i18n import VERSION, t
from ui.theme import GOLD, mk_label
from ui.widgets import Avatar, Chip, GradientLabel, SpotFrame, mk_panel, page_header, section_title
from ui import icons

_LINKS = {
    "discord": "https://discord.com/users/1116853480796213290",
    "facebook": "https://www.facebook.com/bo7medx",
    "tiktok": "https://www.tiktok.com/@bo7medx",
    "youtube": "https://www.youtube.com/@bo7med-x",
    "telegram": "https://t.me/pvt_bo",
    "github": "https://github.com/bo7med-x",
}

PLATFORMS = (
    ("discord", "Discord", "#5865F2", "#5865F2", [("#FFFFFF", 0, 0)], 30),
    ("facebook", "Facebook", "#1877F2", "#FFFFFF", [("#1877F2", 0, 0)], 40),
    ("tiktok", "TikTok", "#25F4EE", "#000000",
     [("#25F4EE", -0.55, -0.55), ("#FE2C55", 0.55, 0.55), ("#FFFFFF", 0, 0)], 28),
    ("youtube", "YouTube", "#FF0000", "#FFFFFF", [("#FF0000", 0, 0)], 38),
    ("telegram", "Telegram", "#26A5E4", "#FFFFFF", [("#26A5E4", 0, 0)], 40),
    ("github", "GitHub", "#8B949E", "#FFFFFF", [("#181717", 0, 0)], 36),
)


def load_links() -> dict:
    return dict(_LINKS)


def _valid(url) -> bool:
    return isinstance(url, str) and url.strip().lower().startswith(("https://", "http://"))


class LinkCard(SpotFrame):
    clicked = Signal()

    def __init__(self, key, name, color, tile, layers, gsize, url):
        super().__init__(color, 1.0, 16, clickable=True)
        self.setObjectName("card")
        self.url = url.strip() if _valid(url) else ""
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(86)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(14)
        badge = QLabel()
        badge.setAlignment(Qt.AlignCenter)
        badge.setFixedSize(48, 48)
        badge.setPixmap(icons.brand_pixmap(key, layers, gsize, 2.0))
        badge.setStyleSheet(f"background:{tile}; border-radius:14px;")
        lay.addWidget(badge)
        col = QVBoxLayout()
        col.setSpacing(1)
        col.addWidget(mk_label(name, "cardTitle"))
        sub = self.url.replace("https://", "").replace("http://", "").rstrip("/") if self.url \
            else t("link_missing")
        s = mk_label(sub, "muted")
        s.setLayoutDirection(Qt.LeftToRight)
        col.addWidget(s)
        lay.addLayout(col, 1)
        arrow = icons.IconLabel("play" if self.url else "lock", "#9FB4D4" if self.url else "#55627C", 16)
        lay.addWidget(arrow)

    def mouseReleaseEvent(self, e):
        inside = e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint())
        super().mouseReleaseEvent(e)
        if inside:
            self.clicked.emit()


class AboutPage(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(14)
        self.header = page_header(t("nav_about"))
        lay.addWidget(self.header)

        self.dev = dev = mk_panel(GOLD, 0.4)
        dl = QHBoxLayout(dev)
        dl.setContentsMargins(24, 20, 24, 20)
        dl.setSpacing(20)
        dl.addWidget(Avatar("BO7MEDX", 84), 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(4)
        col.addWidget(section_title("sparkles", t("about_dev")))
        name = GradientLabel("BO7MEDX", 30, brand=True)
        name.setLayoutDirection(Qt.LeftToRight)
        col.addWidget(name, 0, Qt.AlignLeft)
        col.addWidget(mk_label(t("about_role"), "h2"))
        col.addWidget(mk_label(t("about_text"), "muted", wrap=True))
        chips = QHBoxLayout()
        chips.setSpacing(8)
        chips.addWidget(Chip(f"v{VERSION}", "info", "layers"))
        chips.addWidget(Chip("@BO7MEDX", "gold", "user"))
        chips.addStretch()
        col.addSpacing(6)
        col.addLayout(chips)
        dl.addLayout(col, 1)
        lay.addWidget(dev)

        self.links_panel = lp = mk_panel()
        ll = QVBoxLayout(lp)
        ll.setContentsMargins(22, 16, 22, 20)
        ll.setSpacing(12)
        ll.addWidget(section_title("globe", t("about_links")))
        grid = QGridLayout()
        grid.setSpacing(12)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        links = load_links()
        self.cards = []
        for i, (key, name_, color, tile, layers, gsize) in enumerate(PLATFORMS):
            card = LinkCard(key, name_, color, tile, layers, gsize, links.get(key, ""))
            card.clicked.connect(lambda c=card, n=name_: self._open(c, n))
            grid.addWidget(card, i // 2, i % 2)
            self.cards.append(card)
        ll.addLayout(grid)
        lay.addWidget(lp)
        lay.addStretch()

    def play_in(self):
        cascade([self.header, self.dev, self.links_panel], 0, 90)

    def _open(self, card, name):
        if not card.url:
            self.win.toast.show_msg(t("link_missing_tip", name=name), "warn", 3800)
            return
        if not QDesktopServices.openUrl(QUrl(card.url)):
            self.win.toast.show_msg(t("link_open_failed"), "error")
