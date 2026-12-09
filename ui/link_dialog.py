from PySide6.QtCore import (QAbstractAnimation, QEasingCurve, QPoint, QPropertyAnimation, Qt)
from PySide6.QtWidgets import (QAbstractItemView, QButtonGroup, QDialog, QFrame, QHBoxLayout, QListWidget,
                               QListWidgetItem, QVBoxLayout)
from core.proxy_manager import proxy_manager
from ui.i18n import t
from ui.theme import CYAN, glow, mk_btn, mk_label
from ui.widgets import IconBadge, StatusLine

MODES = (("pool", "lk_mode_pool"), ("one", "lk_mode_one"), ("all", "lk_mode_all"))


class ProxyLinkDialog(QDialog):
    def __init__(self, win, accounts, selected_proxies, current_uid=None):
        super().__init__(win)
        self.accounts = accounts
        self.sel = [p for p in selected_proxies if p in proxy_manager.all_proxies()]
        self.result_msg = ""
        self._shown = False
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setModal(True)
        self.setFixedSize(600, 620)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        card = QFrame()
        card.setObjectName("dialogCard")
        glow(card, CYAN, 46, 110)
        root.addWidget(card)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(26, 22, 26, 20)
        lay.setSpacing(11)

        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(IconBadge("key", CYAN, 38, 19))
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(mk_label(t("lk_title"), "h2"))
        col.addWidget(mk_label(t("lk_sub"), "muted", wrap=True))
        head.addLayout(col, 1)
        lay.addLayout(head)

        lay.addWidget(mk_label(t("lk_mode"), "muted"))
        mrow = QHBoxLayout()
        mrow.setSpacing(8)
        self.g_mode = QButtonGroup(self)
        self.g_mode.setExclusive(True)
        for key, lab in MODES:
            b = mk_btn(t(lab), "choice")
            b.setCheckable(True)
            b.setProperty("key", key)
            self.g_mode.addButton(b)
            mrow.addWidget(b)
        self.g_mode.buttons()[0].setChecked(True)
        self.g_mode.buttonClicked.connect(lambda _b: self._refresh())
        lay.addLayout(mrow)

        top = QHBoxLayout()
        top.addWidget(mk_label(t("lk_accounts"), "muted"), 1)
        top.addWidget(mk_btn(t("lib_select_all"), "ghost", self._check_all, size=14))
        top.addWidget(mk_btn(t("lib_clear"), "ghost", self._check_none, size=14))
        lay.addLayout(top)

        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.NoSelection)
        for i, a in enumerate(accounts, 1):
            pool = proxy_manager.get_pool(a["user_id"])
            tail = f"   •   {t('lk_n_proxies', n=len(pool))}" if pool else ""
            it = QListWidgetItem(f"#{i}   {a['username']}   ({str(a['user_id'])[-4:]}…){tail}")
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked if a["user_id"] == current_uid else Qt.Unchecked)
            it.setData(Qt.UserRole, a["user_id"])
            self.list.addItem(it)
        self.list.itemChanged.connect(lambda _i: self._refresh())
        lay.addWidget(self.list, 1)

        self.status = StatusLine()
        lay.addWidget(self.status)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        self.b_unbind = mk_btn(t("lk_unbind"), "ghostDanger", self._unbind, icon="unlock", size=14)
        btns.addWidget(self.b_unbind)
        btns.addStretch()
        btns.addWidget(mk_btn(t("cancel"), "ghost", self.reject, icon="x", size=15))
        self.b_ok = mk_btn(t("lk_apply"), "primary", self._apply, icon="check", size=16)
        btns.addWidget(self.b_ok)
        lay.addLayout(btns)
        self._refresh()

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

    def _mode(self):
        return self.g_mode.checkedButton().property("key")

    def _checked(self) -> list[int]:
        return [self.list.item(i).data(Qt.UserRole) for i in range(self.list.count())
                if self.list.item(i).checkState() == Qt.Checked]

    def _check_all(self):
        self._set_all(Qt.Checked)

    def _check_none(self):
        self._set_all(Qt.Unchecked)

    def _set_all(self, st):
        self.list.blockSignals(True)
        for i in range(self.list.count()):
            self.list.item(i).setCheckState(st)
        self.list.blockSignals(False)
        self._refresh()

    def _source(self) -> list[str]:
        mode = self._mode()
        enabled = [p for p in proxy_manager.all_proxies() if p not in proxy_manager.disabled_proxies()]
        if mode == "all":
            return enabled
        if mode == "one":
            return self.sel or enabled
        return self.sel

    def _ordered_uids(self) -> list[int]:
        chk = set(self._checked())
        return [a["user_id"] for a in self.accounts if a["user_id"] in chk]

    def _refresh(self):
        uids, src, mode = self._ordered_uids(), self._source(), self._mode()
        self.b_unbind.setEnabled(bool(uids))
        if not uids:
            self.status.set(t("lk_pick_accounts"), "info")
            self.b_ok.setEnabled(False)
            return
        if not src:
            self.status.set(t("lk_pick_proxies"), "warn")
            self.b_ok.setEnabled(False)
            return
        self.b_ok.setEnabled(True)
        if mode == "one":
            n = min(len(uids), len(src))
            msg = t("lk_prev_one", n=n)
            if len(uids) > len(src):
                msg += "  •  " + t("lk_prev_short", n=len(uids) - len(src))
            elif len(src) > len(uids):
                msg += "  •  " + t("lk_prev_extra", n=len(src) - len(uids))
            self.status.set(msg, "warn" if len(uids) > len(src) else "ok")
        else:
            self.status.set(t("lk_prev_pool", p=len(src), u=len(uids)), "ok")

    def _names(self):
        return {a["user_id"]: a["username"] for a in self.accounts}

    def _apply(self):
        uids, src, mode = self._ordered_uids(), self._source(), self._mode()
        if not uids or not src:
            return
        names = self._names()
        if mode == "one":
            n = proxy_manager.assign_one_to_one(uids, src, names)
            self.result_msg = t("lk_done_one", n=n)
        else:
            r = proxy_manager.bind_users(uids, src, names, replace=(mode == "all"))
            self.result_msg = t("lk_done_pool", p=r["proxies"], u=r["users"])
        self.accept()

    def _unbind(self):
        uids = self._ordered_uids()
        n = sum(1 for u in uids if proxy_manager.unbind_user(u))
        self.result_msg = t("lk_done_unbind", n=n)
        self.accept()
