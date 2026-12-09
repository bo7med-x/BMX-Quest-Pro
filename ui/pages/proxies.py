import time

from PySide6.QtCore import (QAbstractAnimation, QEasingCurve, QPoint, QPropertyAnimation, QRectF, QSize,
                            QTimer, Qt)
from PySide6.QtGui import (QColor, QPainter, QPen)
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QHeaderView,
                               QPlainTextEdit, QSizePolicy, QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)
from core.friendly import exc_key
from core.proxy_manager import proxy_manager
from ui.effects import cascade
from ui.animdialog import AnimatedDialog
from ui.i18n import t
from ui import icons
from ui.services import (add_proxies_coro, analyze_proxies, probe_proxy_orbs,
                         read_proxy_text)
from ui.theme import CYAN, GOLD, GREEN, RED, VIOLET, YELLOW, glow, mask_proxy, mk_btn, mk_label
from ui.widgets import Chip, IconBadge, MetricCard, StatusLine, Toggle, mk_panel, page_header, section_title

_WHY = {"format": "p_why_format", "host": "p_why_host", "port": "p_why_port", "scheme": "p_why_scheme"}


class ProxyAddDialog(QDialog):

    def __init__(self, parent):
        super().__init__(parent)
        self.urls: list[str] = []
        self.test_after = False
        self._shown = False
        self.setWindowFlags(Qt.Dialog | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setModal(True)
        self.setAcceptDrops(True)
        self.setFixedSize(580, 540)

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
        head.addWidget(IconBadge("shield", CYAN, 38, 19))
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(mk_label(t("p_add_title"), "h2"))
        col.addWidget(mk_label(t("p_add_hint"), "muted"))
        head.addLayout(col, 1)
        lay.addLayout(head)

        self.edit = QPlainTextEdit()
        self.edit.setObjectName("log")
        self.edit.setPlaceholderText(t("p_paste_ph"))
        self.edit.setLayoutDirection(Qt.LeftToRight)
        self.edit.setLineWrapMode(QPlainTextEdit.NoWrap)
        lay.addWidget(self.edit, 1)
        lay.addWidget(mk_label(t("p_add_formats"), "muted", wrap=True))

        self.status = StatusLine()
        lay.addWidget(self.status)

        trow = QHBoxLayout()
        trow.setSpacing(10)
        self.test_tg = Toggle(False)
        trow.addWidget(self.test_tg)
        trow.addWidget(mk_label(t("p_test_after"), "h2"), 1)
        trow.addWidget(mk_btn(t("p_import_file"), "ghost", self._pick_file, icon="layers", size=15))
        lay.addLayout(trow)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        btns.addStretch()
        btns.addWidget(mk_btn(t("cancel"), "ghost", self.reject, icon="x", size=15))
        self.ok = mk_btn(t("p_add"), "primary", self._submit, icon="plus", size=16)
        self.ok.setEnabled(False)
        btns.addWidget(self.ok)
        lay.addLayout(btns)

        self._deb = QTimer(self)
        self._deb.setSingleShot(True)
        self._deb.setInterval(160)
        self._deb.timeout.connect(self._analyze)
        self.edit.textChanged.connect(self._deb.start)

    def showEvent(self, e):
        super().showEvent(e)
        if self._shown:
            return
        self._shown = True
        end = self.pos()
        self.move(end.x(), end.y() + 24)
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

    def _pick_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, t("p_pick_file"), "", "Text (*.txt *.list *.csv *.proxies);;All (*)")
        if path:
            self._load_file(path)

    def _load_file(self, path):
        try:
            txt = read_proxy_text(path)
        except Exception:
            self.status.set(t("p_file_error"), "err")
            return
        cur = self.edit.toPlainText().rstrip()
        self.edit.setPlainText((cur + "\n" if cur else "") + txt.strip())
        self._analyze()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            if u.isLocalFile():
                self._load_file(u.toLocalFile())

    def _analyze(self):
        txt = self.edit.toPlainText()
        if not txt.strip():
            self.status.set("", "")
            self.ok.setEnabled(False)
            self.ok.setText(t("p_add"))
            self.urls = []
            return
        r = analyze_proxies(txt)
        ok, bad = len(r["good"]), len(r["invalid"])
        lines = [t("p_summary", ok=ok, dup=r["duplicates"], have=r["exists"], bad=bad)]
        if r["unsupported"]:
            lines.append(t("p_socks_n", n=len(r["unsupported"])))
        if bad:
            line, why = r["invalid"][0]
            lines.append(t("p_first_bad", why=t(_WHY.get(why, "p_why_format")), line=line[:50]))
        self.status.set("\n".join(lines), "ok" if ok and not bad else ("warn" if ok else "err"))
        self.urls = r["good"]
        self.ok.setEnabled(ok > 0)
        self.ok.setText(f"{t('p_add')} ({ok})" if ok else t("p_add"))

    def _submit(self):
        self._analyze()
        if not self.urls:
            return
        self.test_after = self.test_tg.isChecked()
        self.accept()


class OrbsProbeDialog(AnimatedDialog):

    _COLORS = {"more": GREEN, "same": YELLOW, "less": RED, "zero": RED, "nobase": CYAN}

    def __init__(self, parent, proxy: str, r: dict):
        super().__init__(parent)
        lay = self.card_layout(GOLD)
        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(IconBadge("bolt", GOLD, 38, 19), 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(0)
        col.addWidget(mk_label(t("p_orbs_title"), "h2"))
        sub = mk_label(mask_proxy(proxy)[:60], "muted")
        sub.setLayoutDirection(Qt.LeftToRight)
        col.addWidget(sub)
        head.addLayout(col, 1)
        lay.addLayout(head)

        lay.addWidget(mk_label(f"{t('p_orbs_acc')}: {r['acc']}", "muted"))
        now_o = format(r["orbs"], ",")
        now = t("p_orbs_quests", n=r["n"]) + " • " + t("p_orbs_unit", o=now_o)
        lay.addWidget(mk_label(t("p_orbs_now") + ": " + now, None, wrap=True))
        if r.get("base_orbs") is not None:
            base_o = format(r["base_orbs"], ",")
            base = t("p_orbs_quests", n=r["base_n"]) + " • " + t("p_orbs_unit", o=base_o)
            lay.addWidget(mk_label(t("p_orbs_base") + ": " + base, "muted", wrap=True))

        v = r["verdict"]
        d = abs((r["orbs"] or 0) - (r.get("base_orbs") or 0))
        verdict = mk_label(t(f"p_orbs_{v}", d=f"{d:,}"), None, wrap=True)
        verdict.setStyleSheet(f"color: {self._COLORS[v]}; font-weight: 800; font-size: 16px;")
        lay.addWidget(verdict)
        lay.addWidget(mk_label(t("p_orbs_note"), "muted", wrap=True))
        lay.addStretch()
        row = QHBoxLayout()
        row.addStretch()
        ok = mk_btn(t("p_orbs_close"), "primary", self.accept, icon="check", size=15)
        ok.setMinimumSize(130, 44)
        row.addWidget(ok)
        lay.addLayout(row)
        ok.setDefault(True)
        self.fit_height(520, 330)


class RowCheck(QAbstractButton):
    """Square checkbox used in the proxy table: gold when checked, cyan outline on hover."""

    def __init__(self):
        super().__init__()
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(24, 24)
        self._hover = False

    def sizeHint(self):
        return QSize(24, 24)

    def enterEvent(self, e):
        self._hover = True
        self.update()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False
        self.update()
        super().leaveEvent(e)

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        on = self.isChecked()
        if on:
            p.setBrush(QColor(246, 183, 60))
            p.setPen(QPen(QColor(255, 215, 130), 1.2))
        else:
            p.setBrush(QColor(255, 255, 255, 14))
            p.setPen(QPen(QColor(56, 214, 240, 220) if self._hover else QColor(255, 255, 255, 90), 1.6))
        p.drawRoundedRect(r, 7, 7)
        if on:
            p.drawPixmap(4, 4, icons.pixmap("check", "#1B1300", 16, 2.0, 2.6))
        p.end()


class LinkConflictDialog(AnimatedDialog):
    """Some selected proxies are already linked to another account: link here too, skip them, or cancel."""

    def __init__(self, parent, n: int, names: str, me: str):
        super().__init__(parent)
        self.choice = None
        self.setFixedSize(500, 270)
        lay = self.card_layout(YELLOW)
        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(IconBadge("link", YELLOW, 40, 20), 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(4)
        col.addWidget(mk_label(t("p_conflict_title"), "h2"))
        col.addWidget(mk_label(t("p_conflict_body", n=n, names=names, me=me), "muted", wrap=True))
        head.addLayout(col, 1)
        lay.addLayout(head)
        lay.addStretch()
        btns = QHBoxLayout()
        btns.setSpacing(10)
        self.b_all = mk_btn(t("p_conflict_all"), "primary", lambda: self._pick("all"), icon="link", size=15)
        self.b_skip = mk_btn(t("p_conflict_skip"), "pxBtn", lambda: self._pick("skip"), icon="check", size=15)
        self.b_no = mk_btn(t("cancel"), "ghost", self.reject, icon="x", size=15)
        btns.addWidget(self.b_all)
        btns.addWidget(self.b_skip)
        btns.addStretch()
        btns.addWidget(self.b_no)
        lay.addLayout(btns)
        self.b_no.setDefault(True)
        self.b_no.setFocus()

    def _pick(self, c):
        self.choice = c
        self.accept()


class ProxiesPage(QWidget):
    def __init__(self, win, account=None):
        super().__init__()
        self.win = win
        self.account = account
        self._busy = False
        self._probe_at = {}
        self._armed = None             # selection waiting for delete confirmation (tuple)
        self._arm_timer = QTimer(self)
        self._arm_timer.setSingleShot(True)
        self._arm_timer.setInterval(3000)
        self._arm_timer.timeout.connect(self._disarm)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(14)
        self.header = page_header(t("proxies_title"))
        lay.addWidget(self.header)

        grid = QGridLayout()
        grid.setSpacing(10)
        specs = [("p_total", "total", "#FFFFFF"), ("p_alive", "alive", GREEN),
                 ("p_dead", "dead", RED), ("p_disabled", "disabled", YELLOW),
                 ("p_assigned", "assigned_users", VIOLET), ("p_free", "free", CYAN)]
        self.cards = {}
        for i, (lk, sk, col) in enumerate(specs):
            c = MetricCard(t(lk), col)
            self.cards[sk] = c
            grid.addWidget(c, 0, i)
            grid.setColumnStretch(i, 1)
        lay.addLayout(grid)

        self.bar_w = QWidget()
        bar = QHBoxLayout(self.bar_w)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(10)
        self.b_add = mk_btn(t("p_add"), "primary", self._add, icon="plus", size=15)
        self.b_check = mk_btn(t("p_check"), "pxBtn", self._check, icon="radar", size=16)
        self.b_prune = mk_btn(t("p_prune"), "pxBtn", self._prune, icon="broom", size=16)
        self.b_reload = mk_btn(t("p_reload"), "pxBtn", self._reload, icon="refresh", size=16)
        for b in (self.b_add, self.b_check, self.b_prune, self.b_reload):
            bar.addWidget(b)
        bar.addStretch()
        self.state = Chip("", "info", "clock")
        self.state.hide()
        bar.addWidget(self.state)
        lay.addWidget(self.bar_w)

        self.panel = panel = mk_panel()
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(18, 14, 18, 16)
        pl.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(section_title("shield", t("proxies_title"), CYAN))
        head.addStretch()
        self.sel_lbl = mk_label("", "muted")
        head.addWidget(self.sel_lbl)
        self.b_bind = mk_btn(t("p_bind_me"), "pxAccent", self._bind_sel, icon="link", size=16)
        self.b_unlink = mk_btn(t("p_unlink"), "pxBtn", self._unlink_sel, icon="unlink", size=16)
        self.b_toggle = mk_btn(t("p_disable"), "pxWarn", self._toggle_sel, icon="power", size=16)
        self.b_del = mk_btn(t("p_delete"), "pxDanger", self._delete_sel, icon="trash", size=16)
        head.addWidget(self.b_bind)
        head.addWidget(self.b_unlink)
        head.addWidget(self.b_toggle)
        head.addWidget(self.b_del)
        pl.addLayout(head)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["", "#", "Proxy", t("p_col_type"), t("p_col_status"), t("p_col_user"), t("p_col_orbs")])
        self.table.setObjectName("proxyTable")
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(46)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.NoSelection)        # selection = the row checkboxes only
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setLayoutDirection(Qt.LeftToRight)
        self.table.setMouseTracking(True)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.Fixed)
        hh.resizeSection(0, 52)
        hh.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(2, QHeaderView.Stretch)
        for c in (3, 4, 5):
            hh.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        hh.setSectionResizeMode(6, QHeaderView.Fixed)
        hh.resizeSection(6, 84)
        hh.setSectionsClickable(True)
        self.table.model().setHeaderData(0, Qt.Horizontal, t("p_select_all"), Qt.ToolTipRole)
        hh.sectionClicked.connect(self._header_clicked)
        self.all_cb = RowCheck()
        self.all_cb.setParent(hh)
        self.all_cb.setToolTip(t("p_select_all"))
        self.all_cb.clicked.connect(lambda _=False: self._set_all(self.all_cb.isChecked()))
        hh.sectionResized.connect(lambda *_: self._place_all_cb())
        hh.geometriesChanged.connect(self._place_all_cb)
        self.table.cellClicked.connect(self._row_clicked)

        empty = QWidget()
        el = QVBoxLayout(empty)
        el.addStretch()
        el.addWidget(IconBadge("shield", CYAN, 52, 26), 0, Qt.AlignHCenter)
        el.addSpacing(8)
        em = mk_label(t("p_none_all"), "muted")
        em.setAlignment(Qt.AlignCenter)
        el.addWidget(em)
        el.addSpacing(6)
        el.addWidget(mk_btn(t("p_add"), "primary", self._add, icon="plus", size=15), 0, Qt.AlignHCenter)
        el.addStretch()
        self.tstack = QStackedWidget()
        self.tstack.addWidget(empty)
        self.tstack.addWidget(self.table)
        pl.addWidget(self.tstack, 1)
        lay.addWidget(panel, 1)

        self.reload_view()

    def play_in(self):
        cascade([self.header] + list(self.cards.values()) + [self.bar_w, self.panel], 0, 60)

    def _check_at(self, r):
        host = self.table.cellWidget(r, 0)
        return host.findChild(RowCheck) if host is not None else None

    def _selected_all(self) -> list[str]:
        out = []
        for r in range(self.table.rowCount()):
            cb = self._check_at(r)
            it = self.table.item(r, 1)
            if cb is not None and it is not None and cb.isChecked():
                out.append(it.data(Qt.UserRole))
        return out

    def _row_clicked(self, r, c):
        if c in (0, 6):
            return
        cb = self._check_at(r)
        if cb is not None:
            cb.toggle()

    def _place_all_cb(self):
        hh = self.table.horizontalHeader()
        x = hh.sectionViewportPosition(0) + (hh.sectionSize(0) - self.all_cb.width()) // 2
        y = (hh.height() - self.all_cb.height()) // 2
        self.all_cb.move(x, max(0, y))
        self.all_cb.show()
        self.all_cb.raise_()

    def showEvent(self, e):
        super().showEvent(e)
        self._place_all_cb()

    def _header_clicked(self, c):
        if c == 0:
            self.all_cb.click()

    def _set_all(self, want):
        for r in range(self.table.rowCount()):
            b = self._check_at(r)
            if b is not None and b.isChecked() != want:
                b.setChecked(want)

    def _on_check(self, r, on):
        for c in range(1, 6):
            it = self.table.item(r, c)
            if it is not None:
                it.setData(Qt.BackgroundRole, QColor(246, 183, 60, 40) if on else None)
        self._sync_actions()

    def reload_view(self):
        keep = set(self._selected_all())
        s = proxy_manager.stats()
        for k, c in self.cards.items():
            c.set(s.get(k, 0))
        allp = proxy_manager.all_proxies()
        dis = set(proxy_manager.disabled_proxies())
        self.table.setUpdatesEnabled(False)
        self.table.setRowCount(0)
        for n, p in enumerate(allp, 1):
            r = self.table.rowCount()
            self.table.insertRow(r)
            if p in dis:
                st, col = t("p_s_disabled"), YELLOW
            elif not proxy_manager.is_alive(p):
                st, col = t("p_s_dead"), RED
            else:
                st, col = t("p_s_alive"), GREEN
            it0 = QTableWidgetItem(f"#{n}")
            it0.setData(Qt.UserRole, p)
            self.table.setItem(r, 0, QTableWidgetItem(""))
            cb = RowCheck()
            cb.toggled.connect(lambda on, row=r: self._on_check(row, on))
            chost = QWidget()
            chl = QHBoxLayout(chost)
            chl.setContentsMargins(0, 0, 0, 0)
            chl.addWidget(cb, 0, Qt.AlignCenter)
            self.table.setCellWidget(r, 0, chost)
            scheme = p.split("://", 1)[0].upper() if "://" in p else "HTTP"
            it3 = QTableWidgetItem("● " + st)
            it3.setForeground(QColor(col))
            cells = (it0, QTableWidgetItem(mask_proxy(p)[:90]), QTableWidgetItem(scheme), it3,
                     QTableWidgetItem(self._owner_text(p)))
            for c, it in enumerate(cells):
                self.table.setItem(r, c + 1, it)
            self.table.setItem(r, 6, QTableWidgetItem(""))
            ob = mk_btn("", "pxOrb", None, icon="orb", size=20)
            ob.setFixedSize(42, 30)
            ob.setToolTip(t("p_orbs_tip"))
            ob.clicked.connect(lambda _c=False, px=p: self._probe_orbs(px))
            host = QWidget()
            hl = QHBoxLayout(host)
            hl.setContentsMargins(0, 0, 0, 0)
            hl.addWidget(ob, 0, Qt.AlignCenter)
            host.setEnabled(not self._busy)
            self.table.setCellWidget(r, 6, host)
            if p in keep:
                cb.setChecked(True)
        self.table.setUpdatesEnabled(True)
        self.tstack.setCurrentIndex(1 if allp else 0)
        self._sync_actions()

    def _probe_orbs(self, proxy):
        if self._busy:
            return
        now = time.monotonic()
        if now - self._probe_at.get(proxy, 0) < 20:
            self.win.toast.show_msg(t("p_orbs_wait"), "warn", 2500)
            return
        self._probe_at[proxy] = now
        self._set_busy(True, t("p_orbs_checking"))
        self.win.busy.start(t("p_orbs_checking"))
        uid = self.account["user_id"] if self.account else None
        self.win.bridge.submit(probe_proxy_orbs(proxy, uid), lambda r, exc, px=proxy: self._probe_done(px, r, exc))

    def _probe_done(self, proxy, r, exc):
        self.win.busy.done()
        self._set_busy(False)
        if exc or not r:
            self.win.toast.show_msg(t(exc_key(exc)) if exc else t("err_unknown"), "error", 4200)
        elif not r.get("ok"):
            self.win.toast.show_msg(t(r.get("key", "err_unknown")), "error", 4200)
        else:
            OrbsProbeDialog(self.win, proxy, r).exec()

    def _owner_text(self, p):
        users = proxy_manager.users_with_proxy(p)
        if not users:
            return "—"

        def nm(uid):
            name = ""
            if self.account and uid == self.account["user_id"]:
                name = self.account.get("username", "")
            return name or proxy_manager.owner_name(uid) or f"ID …{str(uid)[-4:]}"

        names = [nm(u) for u in users]
        txt = " ، ".join(names[:2]) + (f"  +{len(names) - 2}" if len(names) > 2 else "")
        return f"{txt}  ({t('p_s_pinned')})" if any(proxy_manager.is_pinned(u) for u in users) else txt

    def _uname(self, uid):
        if self.account and uid == self.account["user_id"]:
            name = self.account.get("username", "")
        else:
            name = ""
        return name or proxy_manager.owner_name(uid) or f"ID ...{str(uid)[-4:]}"

    def _bind_sel(self):
        """Link the checked proxies to the current account; ask first if some belong to another account."""
        if self._busy:
            return
        sel = self._selected_all()
        if not sel:
            self.win.toast.show_msg(t("select_row"), "warn")
            return
        if not self.account:
            self.win.toast.show_msg(t("p_no_account"), "warn", 3200)
            return
        uid = self.account["user_id"]
        me = self._uname(uid)
        taken, others = set(), []
        for p in sel:
            ou = [u for u in proxy_manager.users_with_proxy(p) if u != uid and proxy_manager.is_pinned(u)]
            if ou:
                taken.add(p)
                others += [self._uname(u) for u in ou]
        if taken:
            names = " ، ".join(list(dict.fromkeys(others))[:3])
            dlg = LinkConflictDialog(self.win, len(taken), names, me)
            g = self.win.geometry()
            dlg.move(g.center().x() - dlg.width() // 2, g.center().y() - dlg.height() // 2)
            if not dlg.exec() or not dlg.choice:
                return
            if dlg.choice == "skip":
                sel = [p for p in sel if p not in taken]
        if not sel:
            self.win.toast.show_msg(t("p_none_new_link"), "warn", 2600)
            return
        r = proxy_manager.bind_users([uid], sel, {uid: me})
        self.win.toast.show_msg(t("p_linked_here", n=r["proxies"], name=me), "success", 3000)
        self.reload_view()

    def _unlink_sel(self):
        """Remove the checked proxies from every account holding them."""
        sel = self._selected_all()
        if not sel:
            self.win.toast.show_msg(t("select_row"), "warn")
            return
        n = sum(proxy_manager.unbind_proxy(p) for p in sel)
        self.win.toast.show_msg(t("p_unlinked", n=n) if n else t("p_none_linked"), "success" if n else "warn", 2600)
        self.reload_view()

    def _sync_actions(self):
        sel = self._selected_all()
        has = bool(sel)
        self.sel_lbl.setText(t("p_sel_count", n=len(sel)) if has else "")
        total = self.table.rowCount()
        self.all_cb.blockSignals(True)
        self.all_cb.setChecked(total > 0 and len(sel) == total)
        self.all_cb.blockSignals(False)
        self.b_toggle.setEnabled(has and not self._busy)
        self.b_del.setEnabled(has and not self._busy)
        self.b_bind.setEnabled(has and not self._busy)
        self.b_unlink.setEnabled(has and not self._busy
                                 and any(proxy_manager.users_with_proxy(x) for x in sel))
        dis = set(proxy_manager.disabled_proxies())
        self.b_toggle.setText(t("p_enable") if has and all(x in dis for x in sel) else t("p_disable"))
        if self._armed is not None and self._armed != tuple(sel):
            self._disarm()

    def _set_busy(self, on, text=""):
        self._busy = on
        for b in (self.b_add, self.b_check, self.b_prune, self.b_reload):
            b.setEnabled(not on)
        for r in range(self.table.rowCount()):
            w = self.table.cellWidget(r, 6)
            if w is not None:
                w.setEnabled(not on)
        self.state.setVisible(on)
        self.state.set(text)
        self._sync_actions()

    def _add(self):
        if self._busy:
            return
        dlg = ProxyAddDialog(self.win)
        g = self.win.geometry()
        dlg.move(g.center().x() - dlg.width() // 2, g.center().y() - dlg.height() // 2)
        if not (dlg.exec() and dlg.urls):
            return
        self._set_busy(True, t("p_add_title"))
        self.win.busy.start(t("p_add_title"))
        self.win.bridge.submit(add_proxies_coro(dlg.urls, dlg.test_after), self._added)

    def _added(self, r, exc):
        self.win.busy.done()
        self._set_busy(False)
        if exc or not r:
            self.win.toast.show_msg(t(exc_key(exc)) if exc else t("err_unknown"), "error", 4200)
        elif not r["added"]:
            self.win.toast.show_msg(t("p_none_new"), "warn")
        else:
            msg = t("p_added", n=r["added"])
            if r.get("health"):
                msg += "  •  " + t("p_check_done", ok=r["health"]["ok"], fail=r["health"]["fail"])
            self.win.toast.show_msg(msg, "success", 3800)
            self.win.confetti.burst(n=60, power=0.5)
        self.reload_view()

    def _check(self):
        if self._busy:
            return
        self._set_busy(True, t("p_checking"))
        self.win.busy.start(t("p_checking"))
        self.win.bridge.submit(proxy_manager.health_check(timeout=8), self._check_done)

    def _check_done(self, r, exc):
        self.win.busy.done()
        self._set_busy(False)
        if exc or not r:
            self.win.toast.show_msg(t(exc_key(exc)) if exc else t("err_unknown"), "error", 4200)
        elif r.get("offline"):
            self.win.toast.show_msg(t("p_offline"), "warn", 4200)
        else:
            self.win.toast.show_msg(t("p_check_done", ok=r["ok"], fail=r["fail"]), "success")
        self.reload_view()

    def _prune(self):
        if self._busy:
            return
        self._set_busy(True, t("p_pruning"))
        self.win.busy.start(t("p_pruning"))
        self.win.bridge.submit(proxy_manager.prune_dead_now(), self._prune_done)

    def _prune_done(self, r, exc):
        self.win.busy.done()
        self._set_busy(False)
        if exc or not r:
            self.win.toast.show_msg(t(exc_key(exc)) if exc else t("err_unknown"), "error", 4200)
        elif r.get("offline"):
            self.win.toast.show_msg(t("p_offline"), "warn", 4200)
        elif r.get("fail") and not r.get("ok"):
            self.win.toast.show_msg(t("p_all_failed"), "warn", 5200)
        else:
            msg = t("p_prune_done", removed=len(r["removed"]), reassigned=r["reassigned"])
            if r.get("kept"):
                msg += "  •  " + t("p_kept_pinned", n=r["kept"])
            if r.get("orphaned_users"):
                msg += "  •  " + t("p_orphaned", n=len(r["orphaned_users"]))
            self.win.toast.show_msg(msg, "success")
        self.reload_view()

    def _reload(self):
        n = proxy_manager.load()
        self.win.toast.show_msg(t("p_reloaded", n=n), "success")
        self.reload_view()

    def _toggle_sel(self):
        sel = self._selected_all()
        if not sel:
            self.win.toast.show_msg(t("select_row"), "warn")
            return
        dis = set(proxy_manager.disabled_proxies())
        if all(p in dis for p in sel):
            for p in sel:
                proxy_manager.enable_proxy(p)
            self.win.toast.show_msg(t("p_enabled_n", n=len(sel)), "success", 1800)
        else:
            for p in sel:
                proxy_manager.disable_proxy(p)
            self.win.toast.show_msg(t("p_disabled_n", n=len(sel)), "success", 1800)
        self.reload_view()

    def _disarm(self):
        self._armed = None
        self._arm_timer.stop()
        self.b_del.setText(t("p_delete"))

    def _delete_sel(self):
        sel = tuple(self._selected_all())
        if not sel:
            self.win.toast.show_msg(t("select_row"), "warn")
            return
        if self._armed != sel:                     # first press: ask for confirmation
            self._armed = sel
            self.b_del.setText(t("p_confirm_del"))
            self._arm_timer.start()
            return
        self._disarm()
        for p in sel:
            proxy_manager.remove_proxy(p)
        self.win.toast.show_msg(t("p_deleted_n", n=len(sel)), "success", 1800)
        self.reload_view()
