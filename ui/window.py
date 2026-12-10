from PySide6.QtCore import (QEasingCurve, QPropertyAnimation, QTimer, Qt)
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QHBoxLayout, QSizeGrip, QVBoxLayout, QWidget)
from ui.dialogs import TaskOverlay
from ui.problem_dialog import install_crash_popup
from ui.effects import ButtonFX, FadeStack, StrayWindowGuard
from ui.fx import ConfettiBurst
from core.version import APP_NAME
from ui.i18n import VERSION, apply_direction, t
from ui.sfx import sfx
from ui.updates import UpdateManager, show_update_dialog
from ui.loader import BusyBar
from ui.animdialog import ConfirmDialog
from ui.pages.accounts import AccountsView, AddTokenDialog, LoadingView
from ui.pages.shell import AccountShell
from ui.services import (Bridge, _undecryptable, boot_coro, db, delete_account_coro, load_all_accounts,
                         prefs, sync_avatars_coro)
from ui.theme import mk_btn, mk_label
from ui.widgets import AuroraShell, Chip, GradientLabel, Logo, Toast
import os
import sys
from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFont, QFontDatabase
from ui.theme import BRAND_FONT


APP_ID = "bmx.quest.pro"


def app_icon() -> QIcon:
    from PySide6.QtGui import QPixmap
    from core.asset_pack import load_asset
    data = load_asset("icon.png")
    if data:
        pm = QPixmap()
        if pm.loadFromData(data) and not pm.isNull():
            return QIcon(pm)
    return QIcon(Logo(128).grab())


class TitleBar(QWidget):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.setFixedHeight(50)
        self.setLayoutDirection(Qt.LeftToRight)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(22, 10, 12, 0)
        lay.setSpacing(10)
        lay.addWidget(Logo(34))
        lay.addWidget(GradientLabel(APP_NAME, 24, brand=True))
        lay.addWidget(Chip(f"v{VERSION}", "info"))
        lay.addStretch()
        lay.addWidget(mk_label("@BO7MEDX", "muted"))
        lay.addSpacing(8)
        mn = mk_btn("", "winBtn", win.showMinimized, icon="minus", size=15)
        cl = mk_btn("", "winClose", win.close, icon="x", size=15)
        mn.setToolTip("Minimize")
        cl.setToolTip("Close")
        lay.addWidget(mn)
        lay.addWidget(cl)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.win.windowHandle():
            self.win.windowHandle().startSystemMove()
            e.accept()


def _stop_fake_games():
    try:
        from core.fake_game import stop_all
        stop_all()
    except Exception:
        pass


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setMinimumSize(1080, 700)
        scr = QApplication.primaryScreen().availableGeometry() if QApplication.primaryScreen() else None
        w, h = 1220, 780
        if scr is not None:
            w, h = min(w, scr.width() - 24), min(h, scr.height() - 24)
            self.setMinimumSize(min(1080, w), min(700, h))
        self.resize(w, h)

        self.bridge = Bridge()
        self._current = ("loading", None)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        self.aurora = AuroraShell()
        root.addWidget(self.aurora)
        sl = QVBoxLayout(self.aurora)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(0)
        sl.addWidget(TitleBar(self))
        self.stack = FadeStack()
        sl.addWidget(self.stack, 1)

        self.busy = BusyBar(self)
        self.confetti = ConfettiBurst(self)
        self.overlay = TaskOverlay(self)
        install_crash_popup(self)
        self.toast = Toast(self)
        self.grip = QSizeGrip(self)
        self.updates = UpdateManager(self)
        self.updates.checked.connect(self._update_checked)
        self._update_prompted = set()
        QTimer.singleShot(0, self.boot)
        QTimer.singleShot(3500, lambda: self.updates.check(False))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.grip.move(self.width() - 20, self.height() - 20)
        if self.confetti.isVisible():
            self.confetti.setGeometry(self.rect())
        if self.busy.isVisible():
            self.busy.place()
        if self.overlay.isVisible():
            self.overlay.setGeometry(0, 50, self.width(), max(0, self.height() - 50))

    def _update_checked(self, info, _err, manual):
        if info is None or manual or info.version in self._update_prompted:
            return
        if not self.isVisible() or self.overlay.isVisible() or self.overlay.active:
            return
        self._update_prompted.add(info.version)
        sfx.play("notify")
        show_update_dialog(self, info)

    # ── navigation ──
    def set_view(self, w):
        self.busy.reset()
        self.stack.fade_to(w)

    def boot(self):
        self.set_view(LoadingView(t("loading_db")))
        self.bridge.submit(boot_coro(), self._booted)

    def _booted(self, _n, exc):
        if exc:
            self.toast.show_msg(f"{t('boot_failed')}: {exc}", "error", 6000)
            return
        apply_direction()
        self.aurora.set_background(prefs.get("bg", "twilight"))
        from core.discord_rpc import rpc
        rpc.set_enabled(prefs["rpc"])
        sfx.set_enabled(prefs.get("sfx", True))
        sfx.set_volume(prefs.get("sfx_vol", 70))
        self.show_accounts()

    def show_accounts(self, auto_add_if_empty=True):
        self._current = ("accounts", None)
        self.set_view(LoadingView(t("loading_accounts")))
        self.bridge.submit(load_all_accounts(),
                           lambda res, exc: self._accounts_loaded(res or [], auto_add_if_empty))

    def _accounts_loaded(self, accounts, auto_add):
        if self._current[0] != "accounts":
            return
        if _undecryptable["n"]:
            self.toast.show_msg(t("undecryptable", n=_undecryptable["n"]), "warn", 6000)
        v = AccountsView(accounts)
        v.selected.connect(self.open_account)
        v.addRequested.connect(self.add_account)
        v.deleteRequested.connect(self.delete_account)
        v.exitRequested.connect(self.close)
        self.set_view(v)
        if any(not a.get("avatar_path") for a in accounts):
            self.bridge.submit(sync_avatars_coro(accounts), lambda res, exc, v=v: self._avatars_ready(v, res))
        if not accounts and auto_add:
            self.toast.show_msg(t("first_time"), "info", 3500)
            QTimer.singleShot(450, self.add_account)

    def _avatars_ready(self, view, paths):
        if not paths:
            return
        cur = self.stack.currentWidget()
        if cur is view:
            view.set_avatars(paths)
        acct = getattr(cur, "account", None)
        if acct is not None and acct.get("user_id") in paths and hasattr(cur, "avatar"):
            cur.avatar.set_image(paths[acct["user_id"]])

    def _center_dialog(self, dlg):
        g = self.geometry()
        dlg.move(g.center().x() - dlg.width() // 2, g.center().y() - dlg.height() // 2)

    def delete_account(self, acct):
        dlg = ConfirmDialog(self, t("del_title"), t("del_body", name=acct["username"]), t("del_confirm"))
        self._center_dialog(dlg)
        if not dlg.exec():
            return
        self.busy.start(t("del_account"))
        self.bridge.submit(delete_account_coro(acct["user_id"]),
                           lambda res, exc, a=acct: self._deleted(a, res, exc))

    def _deleted(self, acct, res, exc):
        self.busy.done()
        if exc or not res or res[0] != "ok":
            key = t(res[1]) if res and res[0] == "err" else t("err_unknown")
            self.toast.show_msg(key, "error", 4200)
            return
        self.toast.show_msg(t("del_done") + " - " + acct["username"], "success")
        view = self.stack.currentWidget()
        again = lambda: self.show_accounts(False)
        if self._current[0] == "accounts" and isinstance(view, AccountsView):
            view.remove_account(acct["user_id"], again)
        else:
            again()

    def add_account(self):
        dlg = AddTokenDialog(self, self.bridge)
        self._center_dialog(dlg)
        if dlg.exec() and dlg.account:
            if dlg.account.get("_token_updated"):
                self.toast.show_msg(t("token_updated") + " — " + dlg.account["username"], "success", 3500)
            elif dlg.account.get("_duplicate"):
                self.toast.show_msg(t("token_duplicate") + " — " + dlg.account["username"], "warn", 3500)
            else:
                self.toast.show_msg(t("token_saved") + " — " + dlg.account["username"], "success")
                self.confetti.burst(n=110)
            self.open_account(dlg.account)

    def open_account(self, acct, page=0):
        self._current = ("shell", acct, page)
        sh = AccountShell(self, acct, page)
        sh.switchRequested.connect(lambda: self.show_accounts(False))
        sh.exitRequested.connect(self.close)
        sh.languageChanged.connect(lambda: self.open_account(acct, 6))
        self.set_view(sh)

    # ── lifecycle ──
    def closeEvent(self, e):
        _stop_fake_games()
        self.overlay.force_stop()
        self.bridge.call_sync(db.close(), 3)
        self.bridge.stop()
        super().closeEvent(e)


def run():
    from core import crashlog
    crashlog.install()
    if os.name == "nt":
        os.system("")
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except Exception:
            pass
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setWindowIcon(app_icon())

    from core.asset_pack import load_asset
    font_bytes = load_asset("font/font.ttf")
    if font_bytes:
        fid = QFontDatabase.addApplicationFontFromData(font_bytes)
        fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        if fams:
            BRAND_FONT["family"] = fams[0]

    f = QFont()
    f.setFamilies(["Cairo", "Tajawal", "Segoe UI", "Noto Sans Arabic", "Arial"])
    f.setPixelSize(15)
    app.setFont(f)

    qss_bytes = load_asset("theme.qss")
    if qss_bytes:
        app.setStyleSheet(qss_bytes.decode("utf-8"))

    fx = ButtonFX(app)
    app.installEventFilter(fx)

    from core import autostart
    auto = autostart.launched_by_autostart()              # launched with Windows: the network may not be up yet
    if auto:
        autostart.wait_for_network()
    from ui.lang_gate import ensure_language
    if not ensure_language(app):                          # first run only: pick Arabic / English
        sys.exit(0)
    from ui.theme_gate import ensure_theme
    ensure_theme(app)                                     # first run only: pick the theme after the language
    from core.discord_rpc import rpc
    app.aboutToQuit.connect(lambda: rpc.stop(0.3))
    app.aboutToQuit.connect(_stop_fake_games)
    app.aboutToQuit.connect(sfx.shutdown)
    import atexit
    atexit.register(_stop_fake_games)

    revealed = []

    def reveal():
        if revealed:
            return
        revealed.append(1)
        try:
            win = MainWindow()
            app._main_window = win
            app.installEventFilter(StrayWindowGuard(win))
            win.setWindowOpacity(0.0)
            win.show()
            win._fade = QPropertyAnimation(win, b"windowOpacity", win)
            win._fade.setDuration(520)
            win._fade.setStartValue(0.0)
            win._fade.setEndValue(1.0)
            win._fade.setEasingCurve(QEasingCurve.OutCubic)
            win._fade.start()
            if win.screen() is not None:
                win.move(win.screen().availableGeometry().center() - win.rect().center())
            sfx.init_later()
            autostart.refresh_path()
        except Exception:
            import traceback
            crashlog.log("reveal failed: " + traceback.format_exc())
            app.quit()
        finally:
            app.setQuitOnLastWindowClosed(True)

    app.setQuitOnLastWindowClosed(False)
    if auto:
        reveal()
        sys.exit(app.exec())
    try:
        from ui.splash import SplashScreen
        splash = SplashScreen()
        splash.finished.connect(reveal)
        app._splash = splash
        splash.start()
    except Exception:
        reveal()
    sys.exit(app.exec())
