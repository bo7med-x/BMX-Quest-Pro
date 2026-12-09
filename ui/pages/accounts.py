from PySide6.QtCore import (Qt, Signal)
from PySide6.QtWidgets import (QGridLayout, QHBoxLayout, QLineEdit, QScrollArea, QVBoxLayout, QWidget)
from core.proxy_manager import proxy_manager
from ui.animdialog import AnimatedDialog
from ui.effects import cascade, hide_anim
from core.friendly import exc_key
from ui.i18n import t
from ui.loader import Loader
from ui.services import clean_token, add_account_coro
from ui.theme import GOLD, mk_btn, mk_label
from ui.widgets import Avatar, Chip, IconBadge, SpotFrame, StatusLine, page_header
from ui.token_extract_dialog import TokenExtractDialog

class LoadingView(QWidget):
    def __init__(self, text):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.addStretch()
        lay.addWidget(Loader(150), 0, Qt.AlignHCenter)
        lay.addSpacing(12)
        lb = mk_label(text, "h2")
        lb.setAlignment(Qt.AlignCenter)
        lay.addWidget(lb)
        lay.addStretch()


class AccountCard(SpotFrame):
    clicked = Signal()
    deleteRequested = Signal()

    def __init__(self, acct, idx):
        super().__init__(GOLD, 1.0, 16, clickable=True)
        self.uid = acct["user_id"]
        self.setObjectName("card")
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(150)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(4)

        top = QHBoxLayout()
        self.avatar = Avatar(acct["username"], 46, acct.get("avatar_path"))
        top.addWidget(self.avatar)
        top.addStretch()
        top.addWidget(Chip(f"#{idx}", ""), 0, Qt.AlignTop)
        self.del_btn = mk_btn("", "cardDel", self.deleteRequested.emit, icon="trash", size=15)
        self.del_btn.setToolTip(t("del_account"))
        self.del_btn.setFocusPolicy(Qt.NoFocus)
        top.addWidget(self.del_btn, 0, Qt.AlignTop)
        lay.addLayout(top)

        lay.addSpacing(4)
        lay.addWidget(mk_label(acct["username"], "cardTitle"))
        lay.addWidget(mk_label(str(acct["user_id"]), "muted"))
        tok = acct["token"]
        lay.addWidget(mk_label(f"{tok[:12]}…{tok[-6:]}", "mono"))

        lay.addStretch()
        p = proxy_manager.get_assignment(acct["user_id"])
        if p:
            lay.addWidget(Chip(proxy_manager.describe_user(acct["user_id"]), "info", "lock"), 0, Qt.AlignLeft)
        else:
            lay.addWidget(Chip(t("proxy_none"), "warn", "unlock"), 0, Qt.AlignLeft)

    def mouseReleaseEvent(self, e):
        inside = e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint())
        super().mouseReleaseEvent(e)
        if inside:
            self.clicked.emit()


class AddCard(SpotFrame):
    clicked = Signal()

    def __init__(self):
        super().__init__(GOLD, 0.8, 16, clickable=True)
        self.setObjectName("cardAdd")
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(150)
        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.addStretch()
        lay.addWidget(IconBadge("plus", GOLD, 44, 22), 0, Qt.AlignHCenter)
        lb = mk_label(t("add_account_opt"), "addText")
        lb.setAlignment(Qt.AlignCenter)
        lay.addWidget(lb)
        lay.addStretch()

    def mouseReleaseEvent(self, e):
        inside = e.button() == Qt.LeftButton and self.rect().contains(e.position().toPoint())
        super().mouseReleaseEvent(e)
        if inside:
            self.clicked.emit()


class AccountsView(QWidget):
    selected = Signal(dict)
    addRequested = Signal()
    deleteRequested = Signal(dict)
    exitRequested = Signal()

    def __init__(self, accounts):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(36, 4, 36, 24)
        outer.setSpacing(16)
        self.header = page_header(
            t("accounts_title"), t("pick_account"),
            mk_btn(t("exit_short"), "ghostDanger", self.exitRequested.emit, icon="logout"),
        )
        outer.addWidget(self.header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        host = QWidget()
        grid = QGridLayout(host)
        grid.setContentsMargins(2, 2, 2, 2)
        grid.setSpacing(16)
        cols = 3
        for c in range(cols):
            grid.setColumnStretch(c, 1)
        self.cards = []
        for i, a in enumerate(accounts):
            card = AccountCard(a, i + 1)
            card.clicked.connect(lambda a=a: self.selected.emit(a))
            card.deleteRequested.connect(lambda a=a: self.deleteRequested.emit(a))
            grid.addWidget(card, i // cols, i % cols)
            self.cards.append(card)
        add = AddCard()
        add.clicked.connect(self.addRequested.emit)
        n = len(accounts)
        grid.addWidget(add, n // cols, n % cols)
        self.cards.append(add)
        grid.setRowStretch(n // cols + 1, 1)
        scroll.setWidget(host)
        outer.addWidget(scroll, 1)

    def play_in(self):
        cascade([self.header] + self.cards, 0, 60)

    def set_avatars(self, paths):
        for c in self.cards:
            fp = paths.get(getattr(c, "uid", None))
            if fp:
                c.avatar.set_image(fp)

    def remove_account(self, uid, done):
        for c in self.cards:
            if getattr(c, "uid", None) == uid:
                hide_anim(c, 280, 18, done)
                return
        done()


class AddTokenDialog(AnimatedDialog):
    def __init__(self, parent, bridge):
        super().__init__(parent)
        self.bridge = bridge
        self.account = None
        self.setFixedSize(520, 290)

        lay = self.card_layout(GOLD)

        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(IconBadge("key", GOLD, 38, 19))
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(mk_label(t("add_new_token"), "h2"))
        col.addWidget(mk_label(t("paste_token"), "muted"))
        head.addLayout(col, 1)
        lay.addLayout(head)

        row = QHBoxLayout()
        row.setSpacing(8)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText(t("paste_hint"))
        self.edit.setEchoMode(QLineEdit.Password)
        self.edit.setLayoutDirection(Qt.LeftToRight)
        self.edit.returnPressed.connect(self._submit)
        row.addWidget(self.edit, 1)
        eye = mk_btn("", "eye", icon="eye-off", on_icon="eye", size=17)
        eye.setCheckable(True)
        eye.setFixedSize(40, 40)
        eye.setToolTip("Show / hide")
        eye.toggled.connect(lambda on: self.edit.setEchoMode(
            QLineEdit.Normal if on else QLineEdit.Password))
        row.addWidget(eye)
        lay.addLayout(row)

        srow = QHBoxLayout()
        srow.setSpacing(10)
        self.status = StatusLine()
        srow.addWidget(self.status, 1)
        self.dl = Loader(54)
        self.dl.hide()
        srow.addWidget(self.dl)
        lay.addLayout(srow)
        lay.addStretch()

        btns = QHBoxLayout()
        btns.setSpacing(10)

        self.b_extract = mk_btn(
            t("ext_btn"),
            "ghost",
            self._open_extractor,
            icon="layers",
            size=15,
        )
        btns.addWidget(self.b_extract)

        btns.addStretch()
        self.cancel = mk_btn(t("cancel"), "ghost", self.reject, icon="x", size=15)
        self.ok = mk_btn(t("verify_btn"), "primary", self._submit, icon="check", size=16)
        btns.addWidget(self.cancel)
        btns.addWidget(self.ok)
        lay.addLayout(btns)

    def _submit(self):
        token = clean_token(self.edit.text())
        if len(token) < 30:
            self.status.set(t("token_wrong_format"), "err")
            return
        self.ok.setEnabled(False)
        self.edit.setEnabled(False)
        self.status.set(t("verifying"), "info")
        self.dl.show()
        self.bridge.submit(add_account_coro(token), self._done)

    def _done(self, res, exc):
        self.dl.hide()
        self.ok.setEnabled(True)
        self.edit.setEnabled(True)
        if exc or not res:
            self.status.set(t(exc_key(exc)) if exc else t("err_unknown"), "err")
            return
        kind, data = res
        if kind == "ok":
            self.account = data
            self.accept()
        elif kind == "duplicate":
            data["_duplicate"] = True
            self.account = data
            self.accept()
        elif kind == "err":
            self.status.set(t(data), "err")
        else:
            self.status.set(f"{t('error_prefix')}: {data}", "err")

    def _open_extractor(self):
        dlg = TokenExtractDialog(self, self.bridge)
        if not dlg.exec():
            return
        if dlg.added_accounts:
            self.account = dlg.added_accounts[0]
            self.accept()
        elif dlg.duplicate_accounts:
            data = dlg.duplicate_accounts[0]
            data["_duplicate"] = True
            self.account = data
            self.accept()