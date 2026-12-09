from PySide6.QtCore import (QTimer, Qt, Signal)
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget)
from core.proxy_manager import proxy_manager
from ui.effects import cascade
from ui.i18n import t
from ui.orbs_panel import make_orbs_panel
from ui.services import fetch_stats, refresh_profile_coro
from ui.theme import CYAN, GOLD, GREEN, PINK, VIOLET, YELLOW, mk_btn, mk_label
from ui.widgets import Chip, GlowBar, IconBadge, RingStat, mk_panel, page_header, section_title


class DashboardPage(QWidget):
    profileChanged = Signal(dict)

    def __init__(self, account, win):
        super().__init__()
        self.win, self.account = win, account
        self._busy = False
        self._manual = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(14)

        self.refresh_btn = mk_btn(t("refresh"), "ghost", self._manual_refresh, icon="refresh")
        self.state_chip = Chip(t("stats_loading"), "info", "clock")
        self.header = page_header(t("dashboard_title"), account["username"],
                                  [self.state_chip, self.refresh_btn])
        lay.addWidget(self.header)

        # scrollable body (the page got more panels than fit at the minimum window size)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sc.viewport().setAutoFillBackground(False)
        host = QWidget()
        host.setAutoFillBackground(False)
        lay.addWidget(sc, 1)
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 6, 0)
        lay.setSpacing(14)
        sc.setWidget(host)

        # account info
        self.info = info = mk_panel()
        g = QGridLayout(info)
        g.setContentsMargins(22, 16, 22, 16)
        g.setHorizontalSpacing(26)
        g.setVerticalSpacing(14)
        tok = account["token"]
        p = proxy_manager.get_assignment(account["user_id"])
        rows = [
            ("user", t("acc_name"), mk_label(account["username"], "h2")),
            ("hash", t("acc_uid"), mk_label(str(account["user_id"]), "mono")),
            ("key", t("acc_token"), mk_label(f"{tok[:14]}…{tok[-8:]}", "mono")),
            ("lock" if p else "unlock", t("acc_proxy"),
             Chip(proxy_manager.describe_user(account["user_id"]) if p else t("proxy_none"),
                  "info" if p else "warn")),
        ]
        for i, (ic, lb, val) in enumerate(rows):
            cell = QHBoxLayout()
            cell.setSpacing(12)
            cell.addWidget(IconBadge(ic, GOLD if i != 3 else (VIOLET if p else YELLOW), 34, 17))
            col = QVBoxLayout()
            col.setSpacing(1)
            col.addWidget(mk_label(lb, "muted"))
            col.addWidget(val, 0, Qt.AlignLeft)
            cell.addLayout(col, 1)
            g.addLayout(cell, i // 2, i % 2)
        g.setColumnStretch(0, 1)
        g.setColumnStretch(1, 1)
        lay.addWidget(info)

        self.orbs_panel = make_orbs_panel(cols=2)
        self.orbs_panel.layout().addWidget(mk_label(t("o_dash_hint"), "muted", wrap=True))
        lay.addWidget(self.orbs_panel)

        # rings
        self.rings = rings = mk_panel()
        rl = QVBoxLayout(rings)
        rl.setContentsMargins(22, 16, 22, 18)
        rl.setSpacing(8)
        rl.addWidget(section_title("activity", t("acc_stats")))
        rr = QHBoxLayout()
        rr.setSpacing(8)
        self.r_video = RingStat("video", t("stat_video"), CYAN, VIOLET)
        self.r_play = RingStat("gamepad", t("stat_play"), GOLD, PINK)
        self.r_ach = RingStat("trophy", t("stat_ach"), GREEN, CYAN)
        for r in (self.r_video, self.r_play, self.r_ach):
            rr.addWidget(r, 1)
        rl.addLayout(rr, 1)

        ov = QHBoxLayout()
        ov.addWidget(mk_label(t("overall"), "metricLabel"))
        ov.addStretch()
        self.ov_txt = Chip("0 / 0", "gold", "star")
        ov.addWidget(self.ov_txt)
        rl.addLayout(ov)
        self.ov_bar = GlowBar(12, GOLD, PINK)
        rl.addWidget(self.ov_bar)
        lay.addWidget(rings, 1)

        QTimer.singleShot(250, self, self.refresh)

    def play_in(self):
        cascade([self.header, self.info, self.orbs_panel, self.rings], 0, 90)

    def _manual_refresh(self):
        self.refresh(force=True, manual=True)
        self.win.bridge.submit(
            refresh_profile_coro(self.account["token"], self.account["user_id"]), self._profile_done)

    def _profile_done(self, info, exc):
        if exc or not isinstance(info, dict):
            return
        self.account["username"] = info.get("username") or self.account["username"]
        self.account["avatar"] = info.get("avatar")
        self.account["avatar_path"] = info.get("avatar_path")
        self.profileChanged.emit(info)

    def refresh(self, force=False, manual=False):
        if self._busy:
            return
        self._busy = True
        self._manual = manual
        self.refresh_btn.setEnabled(False)
        self.state_chip.set(t("stats_loading"), "info", "clock")
        self.win.bridge.submit(
            fetch_stats(self.account["token"], self.account["user_id"], force), self._got)

    def _got(self, st, exc):
        manual = getattr(self, "_manual", False)
        self._manual = False
        self._busy = False
        self.refresh_btn.setEnabled(True)
        if exc or not isinstance(st, dict):
            self.state_chip.set(t("stats_fail"), "err", "x-circle")
            return
        err = st.get("_error")
        if err:
            if err == "err_401":
                self.state_chip.set(t("stats_token_invalid"), "err", "x-circle")
            else:
                self.state_chip.set(t("stats_fail"), "err", "x-circle")
                self.state_chip.setToolTip(t(err))
            return
        if "video_total" not in st:
            self.state_chip.set(t("stats_fail"), "err", "x-circle")
            return
        meta = st.get("_meta") or {}
        self.r_video.set_data(st.get("video_done", 0), st.get("video_total", 0))
        self.r_play.set_data(st.get("play_done", 0), st.get("play_total", 0))
        self.r_ach.set_data(st.get("ach_done", 0), st.get("ach_total", 0))
        d = st.get("video_done", 0) + st.get("play_done", 0) + st.get("ach_done", 0)
        tt = st.get("video_total", 0) + st.get("play_total", 0) + st.get("ach_total", 0)
        if st.get("orbs"):
            self.orbs_panel.orbs.set_data(st["orbs"])
        self.ov_txt.set(f"{d} / {tt}")
        self.ov_bar.set_fraction(d / tt if tt else 0, 1200)
        self.state_chip.set(t("ready"), "ok", "check-circle")
        self.state_chip.setToolTip(t("lib_cache_tip"))
        if meta.get("error"):
            self.win.toast.show_msg(t(meta["error"]) + " — " + t("lib_showing_saved"), "warn", 4200)
        elif manual and meta.get("source") == "cache":
            self.win.toast.show_msg(t("stats_cached"), "info", 2200)
