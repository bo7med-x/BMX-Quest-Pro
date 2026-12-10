from PySide6.QtCore import (QTimer, Qt, Signal)
from PySide6.QtWidgets import (QGridLayout, QButtonGroup, QFrame, QHBoxLayout, QScrollArea, QSlider,
                               QVBoxLayout, QWidget)
from core import autostart
from core.discord_rpc import rpc
from core.safety import safety
from core.version import APP_NAME, APP_VERSION
from ui.effects import cascade
from ui.i18n import L, _lang, apply_direction, t
from ui.safety_dialogs import confirm_disable_delays, confirm_shorter_delay
from ui.services import (prefs, save_bg_pref, save_lang, save_rpc_pref, save_safe_delays_pref,
                         save_spacing_pref,
                         save_sfx_pref, save_sfx_volume)
from ui.sfx import sfx
from ui.theme import GOLD, mk_btn, mk_label
from ui.updates import err_text, show_update_dialog
from ui.widgets import BACKGROUNDS, BgCard, Chip, Toggle, mk_panel, page_header, section_title


class SettingsPage(QWidget):
    languageChanged = Signal()

    def __init__(self, win):
        super().__init__()
        self.win = win
        outer = QVBoxLayout(self)
        outer.setContentsMargins(2, 2, 2, 2)
        outer.setSpacing(14)
        self.header = page_header(t("nav_settings"))
        outer.addWidget(self.header)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sc.viewport().setAutoFillBackground(False)
        host = QWidget()
        host.setAutoFillBackground(False)
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 6, 0)
        lay.setSpacing(14)
        sc.setWidget(host)
        self.scroll = sc
        outer.addWidget(sc, 1)

        self.lang_panel = panel = mk_panel()
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(22, 16, 22, 20)
        pl.setSpacing(12)
        pl.addWidget(section_title("globe", t("lang_title")))
        row = QHBoxLayout()
        row.setSpacing(12)
        self.group = QButtonGroup(self)
        for i, (code, key) in enumerate((("ar", "lang_ar"), ("en", "lang_en"))):
            b = mk_btn(t(key), "langCard", icon="globe", on_icon="check-circle", size=20)
            b.setCheckable(True)
            b.setChecked(L() == code)
            b.clicked.connect(lambda _=False, c=code: self._set(c))
            self.group.addButton(b, i)
            row.addWidget(b, 1)
        pl.addLayout(row)
        lay.addWidget(panel)

        self._build_background(lay)
        self._build_general(lay)
        self._build_safety(lay)
        self._build_rpc(lay)
        self._build_update(lay)
        lay.addStretch()

    def _build_background(self, lay):
        self.bg_panel = panel = mk_panel()
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(22, 16, 22, 20)
        pl.setSpacing(12)
        pl.addWidget(section_title("sparkles", t("bg_title")))
        pl.addWidget(mk_label(t("bg_hint"), "muted", wrap=True))
        grid = QGridLayout()
        grid.setSpacing(12)
        self.bg_group = QButtonGroup(self)
        self.bg_group.setExclusive(True)
        cur = prefs.get("bg", "twilight")
        for i, bid in enumerate(BACKGROUNDS):
            card = BgCard(bid, t("bg_" + bid))
            card.setChecked(bid == cur)
            card.clicked.connect(lambda _=False, b=bid: self._bg_set(b))
            self.bg_group.addButton(card)
            grid.addWidget(card, i // 3, i % 3)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        pl.addLayout(grid)
        lay.addWidget(panel)

    def _bg_set(self, bid):
        if prefs.get("bg") == bid:
            return
        prefs["bg"] = bid
        self.win.aurora.set_background(bid)
        self.win.bridge.submit(save_bg_pref(bid))

    def _toggle_row(self, pl, title, desc, note, checked, enabled=True):
        row = QHBoxLayout()
        row.setSpacing(12)
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(mk_label(title, "h3"))
        col.addWidget(mk_label(desc, "muted", wrap=True))
        if note:
            col.addWidget(mk_label(note, "muted", wrap=True))
        row.addLayout(col, 1)
        chip = Chip("", "info")
        row.addWidget(chip)
        tg = Toggle(checked)
        tg.setEnabled(enabled)
        row.addWidget(tg)
        pl.addLayout(row)
        return chip, tg

    @staticmethod
    def _onoff(chip, on):
        chip.set(t("rpc_on" if on else "rpc_off"), "ok" if on else "info")

    def _build_general(self, lay):
        self.gen_panel = panel = mk_panel()
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(22, 16, 22, 20)
        pl.setSpacing(14)
        pl.addWidget(section_title("sliders", t("gen_title")))

        self.sfx_chip, self.sfx_toggle = self._toggle_row(
            pl, t("sfx_title"), t("sfx_desc"), "", bool(prefs.get("sfx", True)))
        self._onoff(self.sfx_chip, bool(prefs.get("sfx", True)))
        self.sfx_toggle.toggled.connect(self._sfx_toggled)

        vrow = QHBoxLayout()
        vrow.setSpacing(12)
        vrow.addWidget(mk_label(t("sfx_vol"), "muted"))
        vol = int(prefs.get("sfx_vol", 70))
        self.vol_slider = QSlider(Qt.Horizontal)
        self.vol_slider.setLayoutDirection(Qt.LeftToRight)
        self.vol_slider.setRange(0, 100)
        self.vol_slider.setValue(vol)
        self.vol_slider.setFixedHeight(22)
        self.vol_slider.setCursor(Qt.PointingHandCursor)
        self.vol_slider.setStyleSheet(
            "QSlider::groove:horizontal{height:6px;border-radius:3px;background:rgba(255,255,255,0.12);}"
            f"QSlider::sub-page:horizontal{{height:6px;border-radius:3px;background:{GOLD};}}"
            "QSlider::handle:horizontal{width:16px;height:16px;margin:-5px 0;border-radius:8px;background:#FFFFFF;}")
        self.vol_lbl = mk_label(f"{vol}%", "mono")
        self.vol_lbl.setLayoutDirection(Qt.LeftToRight)
        self.vol_lbl.setMinimumWidth(44)
        vrow.addWidget(self.vol_slider, 1)
        vrow.addWidget(self.vol_lbl)
        pl.addLayout(vrow)
        self._vol_t = QTimer(self)
        self._vol_t.setSingleShot(True)
        self._vol_t.setInterval(350)
        self._vol_t.timeout.connect(self._vol_commit)
        self.vol_slider.valueChanged.connect(self._vol_changed)

        line = QFrame()
        line.setObjectName("hline")
        pl.addWidget(line)

        sup = autostart.supported()
        on = autostart.is_enabled() if sup else False
        self.start_chip, self.start_toggle = self._toggle_row(
            pl, t("startup_title"), t("startup_desc"),
            t("startup_note") if sup else t("startup_unsupported"), on, enabled=sup)
        self._onoff(self.start_chip, on)
        self.start_toggle.toggled.connect(self._startup_toggled)
        lay.addWidget(panel)

    def _vol_changed(self, v):
        self.vol_lbl.setText(f"{int(v)}%")
        prefs["sfx_vol"] = int(v)
        sfx.set_volume(int(v))
        self._vol_t.start()

    def _vol_commit(self):
        self.win.bridge.submit(save_sfx_volume(self.vol_slider.value()))
        sfx.preview("click")

    def _sfx_toggled(self, on):
        prefs["sfx"] = bool(on)
        sfx.set_enabled(bool(on))
        if on:
            sfx.preview("toggle_on")
        self.win.bridge.submit(save_sfx_pref(bool(on)))
        self._onoff(self.sfx_chip, bool(on))

    def _startup_toggled(self, on):
        ok = autostart.set_enabled(bool(on))
        real = autostart.is_enabled()
        if not ok or real != bool(on):
            self.win.toast.show_msg(t("startup_failed"), "error", 3500)
        if real != bool(on):
            self.start_toggle.blockSignals(True)
            self.start_toggle.setChecked(real)
            self.start_toggle.blockSignals(False)
            self.start_toggle._go(real)
        self._onoff(self.start_chip, real)

    def _build_safety(self, lay):
        """Anti-ban protection: mandatory quest delays, risky to disable."""
        self.safe_panel = panel = mk_panel()
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(22, 16, 22, 20)
        pl.setSpacing(12)
        pl.addWidget(section_title("shield", t("sf_title")))
        on = bool(prefs.get("safe_delays", True))
        self.safe_chip, self.safe_toggle = self._toggle_row(
            pl, t("sf_title"), t("sf_desc"), t("sf_note"), on)
        self._safe_label(on)
        self.safe_toggle.toggled.connect(self._safe_toggled)

        row = QHBoxLayout()
        row.setSpacing(12)
        row.addWidget(mk_label(t("sp_label"), "muted"))
        self.sp_slider = QSlider(Qt.Horizontal)
        self.sp_slider.setRange(1, 5)
        self.sp_slider.setPageStep(1)
        self.sp_slider.setValue(int(prefs.get("spacing_min", 5)))
        self.sp_slider.setEnabled(on)
        self.sp_lbl = mk_label(t("sp_value", n=self.sp_slider.value()))
        row.addWidget(self.sp_slider, 1)
        row.addWidget(self.sp_lbl)
        pl.addLayout(row)
        self.sp_slider.valueChanged.connect(lambda v: self.sp_lbl.setText(t("sp_value", n=v)))
        # confirm once the handle is let go, not on every step of a drag
        self._sp_timer = QTimer(self)
        self._sp_timer.setSingleShot(True)
        self._sp_timer.setInterval(600)
        self._sp_timer.timeout.connect(self._spacing_commit)
        self.sp_slider.valueChanged.connect(lambda _v: self._sp_timer.start())
        lay.addWidget(panel)

    def _spacing_commit(self):
        if self.sp_slider.isSliderDown():
            self._sp_timer.start()
            return
        new, old = self.sp_slider.value(), int(prefs.get("spacing_min", 5))
        if new == old:
            return
        if new < old and not confirm_shorter_delay(self.win, new):
            self.sp_slider.setValue(old)
            return
        prefs["spacing_min"] = new
        safety.set_spacing_minutes(new)
        self.win.bridge.submit(save_spacing_pref(new))

    def _safe_label(self, on):
        self.safe_chip.set(t("rpc_on" if on else "rpc_off"), "ok" if on else "warn")

    def _safe_apply(self, on):
        prefs["safe_delays"] = bool(on)
        safety.set_enforced(bool(on))
        self.win.bridge.submit(save_safe_delays_pref(bool(on)))
        self._safe_label(bool(on))
        self.sp_slider.setEnabled(bool(on))

    def _safe_toggled(self, on):
        if on:
            self._safe_apply(True)
            self.win.toast.show_msg(t("sf_on_toast"), "success", 2500)
            return
        # Turning the protection OFF needs explicit, informed confirmation.
        if confirm_disable_delays(self.win):
            self._safe_apply(False)
            self.win.toast.show_msg(t("sf_off_toast"), "warn", 4000)
            return
        self.safe_toggle.blockSignals(True)
        self.safe_toggle.setChecked(True)
        self.safe_toggle.blockSignals(False)
        self.safe_toggle._go(True)
        self._safe_label(True)

    def _build_rpc(self, lay):
        self.rpc_panel = panel = mk_panel()
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(22, 16, 22, 20)
        pl.setSpacing(10)
        pl.addWidget(section_title("bolt", t("rpc_title")))
        row = QHBoxLayout()
        row.setSpacing(12)
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(mk_label(t("rpc_desc"), "muted", wrap=True))
        col.addWidget(mk_label(t("rpc_note"), "muted", wrap=True))
        row.addLayout(col, 1)
        self.rpc_chip = Chip("", "info")
        row.addWidget(self.rpc_chip)
        self.rpc_toggle = Toggle(bool(prefs["rpc"]))
        row.addWidget(self.rpc_toggle)
        pl.addLayout(row)
        self._rpc_label(bool(prefs["rpc"]))
        self.rpc_toggle.toggled.connect(self._rpc_toggled)
        lay.addWidget(panel)

    def _rpc_label(self, on):
        self.rpc_chip.set(t("rpc_on" if on else "rpc_off"), "ok" if on else "info")

    def _rpc_toggled(self, on):
        prefs["rpc"] = bool(on)
        rpc.set_enabled(bool(on))
        self.win.bridge.submit(save_rpc_pref(bool(on)))
        self._rpc_label(bool(on))

    def _build_update(self, lay):
        self.upd_panel = panel = mk_panel()
        pl = QVBoxLayout(panel)
        pl.setContentsMargins(22, 16, 22, 20)
        pl.setSpacing(12)
        pl.addWidget(section_title("bolt", t("upd_title")))
        top = QHBoxLayout()
        top.addWidget(mk_label(f"{APP_NAME}  ·  {t('upd_current')}", "muted"))
        top.addStretch()
        top.addWidget(Chip(f"v{APP_VERSION}", "info"))
        pl.addLayout(top)
        self.upd_status = mk_label("", "muted", wrap=True)
        pl.addWidget(self.upd_status)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.b_check = mk_btn(t("upd_check"), "sec", self._check, icon="refresh", size=16)
        self.b_install = mk_btn(t("upd_install"), "primary", self._install, icon="bolt", size=16)
        self.b_install.hide()
        row.addWidget(self.b_check)
        row.addWidget(self.b_install)
        row.addStretch()
        pl.addLayout(row)
        lay.addWidget(panel)

        self.mgr = getattr(self.win, "updates", None)
        if self.mgr is not None:
            self.mgr.checking.connect(self._on_checking)
            self.mgr.checked.connect(self._on_checked)
            if self.mgr.busy:
                self._on_checking()
            elif self.mgr.latest is not None:
                self._show_found(self.mgr.latest)

    def _check(self):
        if self.mgr is not None:
            self.mgr.check(True)

    def _install(self):
        if self.mgr is not None and self.mgr.latest is not None:
            show_update_dialog(self.win, self.mgr.latest)

    def _on_checking(self):
        self.b_check.setEnabled(False)
        self.b_install.hide()
        self.upd_status.setText(t("upd_checking"))

    def _show_found(self, info):
        self.upd_status.setText(t("upd_found", v=info.version))
        self.b_install.show()

    def _on_checked(self, info, err, _manual):
        self.b_check.setEnabled(True)
        if err:
            self.b_install.hide()
            self.upd_status.setText(t("upd_failed_check") + " — " + err_text(err))
        elif info is None:
            self.b_install.hide()
            self.upd_status.setText(t("upd_uptodate"))
        else:
            self._show_found(info)

    def play_in(self):
        cascade([self.header, self.lang_panel, self.bg_panel, self.gen_panel, self.safe_panel,
                 self.rpc_panel, self.upd_panel], 0, 90)

    def _set(self, code):
        if code == L():
            return
        _lang["code"] = code
        self.win.bridge.submit(save_lang(code))
        apply_direction()
        self.languageChanged.emit()
