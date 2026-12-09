from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QThread, QTimer, Qt, Signal
from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QTextEdit, QVBoxLayout, QWidget)

from core import updater
from core.downloader import Control
from ui import icons
from ui.animdialog import AnimatedDialog
from ui.i18n import t
from ui.loader import Loader
from ui.sfx import sfx
from ui.theme import CYAN, mk_btn, mk_label
from ui.widgets import IconBadge

AUTO_CHECK_MS = 6 * 60 * 60 * 1000


def err_text(code: str) -> str:
    return t(f"upd_err_{code}") if code in {"network", "rate", "http", "bad", "noasset", "size",
                                            "hash", "pkg", "cancelled", "io"} else t("upd_err_unknown")


def fmt_mb(n: int) -> str:
    return f"{n / 1048576:.1f} MB"


def fmt_speed(bps: float) -> str:
    if bps >= 1048576:
        return f"{bps / 1048576:.1f} MB/s"
    return f"{bps / 1024:.0f} KB/s"


def fmt_eta(sec: float) -> str:
    sec = int(max(0, sec))
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


NOTES_QSS = """
QTextEdit#updNotes {
    background: rgba(3, 4, 10, 0.55);
    color: #E9EEF8;
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 12px;
    padding: 10px 12px;
    font-size: 14px;
    selection-background-color: #F6B73C;
    selection-color: #111111;
}
QTextEdit#updNotes:focus { border: 1px solid rgba(56, 214, 240, 0.70); }
QTextEdit#updNotes QScrollBar:vertical { width: 8px; margin: 4px 2px; background: transparent; }
QTextEdit#updNotes QScrollBar::handle:vertical {
    background: rgba(255, 255, 255, 0.18); border-radius: 3px; min-height: 34px;
}
QTextEdit#updNotes QScrollBar::handle:vertical:hover { background: rgba(246, 183, 60, 0.75); }
QTextEdit#updNotes QScrollBar::add-line:vertical, QTextEdit#updNotes QScrollBar::sub-line:vertical,
QTextEdit#updNotes QScrollBar::add-page:vertical, QTextEdit#updNotes QScrollBar::sub-page:vertical {
    background: none; border: none; height: 0;
}
QWidget#updRing {
    background: rgba(3, 4, 10, 0.55);
    border: 1px solid rgba(255, 255, 255, 0.10);
    border-radius: 12px;
}
"""


class _CheckJob(QThread):
    done = Signal(object, str)               # (ReleaseInfo | None, error_code)

    def run(self):
        try:
            self.done.emit(updater.fetch_latest(), "")
        except updater.UpdateError as e:
            self.done.emit(None, e.code)
        except Exception:
            self.done.emit(None, "unknown")


class _DownloadJob(QThread):
    progress = Signal(int, int)
    phase = Signal(str)
    stats = Signal(object)
    done = Signal(str, str)                  # (path, error_code)

    def __init__(self, info: updater.ReleaseInfo):
        super().__init__()
        self.info = info
        self.ctl = Control()

    def cancel(self):
        self.ctl.cancel()

    def pause(self):
        self.ctl.pause()

    def resume(self):
        self.ctl.resume()

    def run(self):
        try:
            p = updater.download(self.info, lambda d, tot: self.progress.emit(d, tot), self.ctl,
                                 lambda ph: self.phase.emit(ph), lambda st: self.stats.emit(st))
            self.done.emit(str(p), "")
        except updater.UpdateError as e:
            self.done.emit("", e.code)
        except Exception:
            self.done.emit("", "unknown")


class UpdateManager(QObject):
    checking = Signal()
    checked = Signal(object, str, bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.latest: updater.ReleaseInfo | None = None
        self._job: _CheckJob | None = None
        self._manual = False
        self.busy = False
        self._timer = QTimer(self)
        self._timer.timeout.connect(lambda: self.check(False))
        self._timer.start(AUTO_CHECK_MS)
        QTimer.singleShot(20000, updater.cleanup)

    def check(self, manual: bool = True):
        if self.busy:
            self._manual = self._manual or manual
            return
        self.busy = True
        self._manual = manual
        self.checking.emit()
        self._job = _CheckJob()
        self._job.done.connect(self._finish)
        self._job.start()

    def _finish(self, info, err):
        self.busy = False
        if not err:
            self.latest = info
        self.checked.emit(info, err, self._manual)


class UpdateDialog(AnimatedDialog):

    def __init__(self, win, info: updater.ReleaseInfo):
        super().__init__(win)
        self.win, self.info = win, info
        self._job: _DownloadJob | None = None
        self._busy = False
        self._paused = False
        self._mode = "download"
        self._pct = 0.0
        self._done_b = 0
        self._total_b = 0
        self._stats: dict = {}
        self.setFixedSize(560, 490)
        lay = self.card_layout(CYAN)

        head = QHBoxLayout()
        head.setSpacing(12)
        head.addWidget(IconBadge("bolt", CYAN, 40, 20), 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        col.addWidget(mk_label(t("upd_available"), "h2"))
        col.addWidget(mk_label(t("upd_versions", cur=updater.APP_VERSION, new=info.version), "muted"))
        head.addLayout(col, 1)
        lay.addLayout(head)

        self.notes_title = mk_label(t("upd_notes"), "h3")
        lay.addWidget(self.notes_title)
        self.notes = notes = QTextEdit()
        notes.setObjectName("updNotes")
        notes.setReadOnly(True)
        notes.setStyleSheet(NOTES_QSS)
        pal = notes.palette()
        for role in (QPalette.Base, QPalette.Window):
            pal.setColor(role, QColor(0, 0, 0, 0))
        pal.setColor(QPalette.Text, QColor("#E9EEF8"))
        notes.setPalette(pal)
        notes.viewport().setAutoFillBackground(False)
        notes.setPlainText(info.notes or t("upd_no_notes"))
        lay.addWidget(notes, 1)

        self.ring_wrap = QWidget()
        self.ring_wrap.setObjectName("updRing")
        self.ring_wrap.setStyleSheet(NOTES_QSS)
        ring_lay = QVBoxLayout(self.ring_wrap)
        ring_lay.setContentsMargins(0, 10, 0, 10)
        ring_row = QHBoxLayout()
        ring_row.addStretch()
        self.loader = Loader(132, True)
        ring_row.addWidget(self.loader)
        ring_row.addStretch()
        ring_lay.addStretch()
        ring_lay.addLayout(ring_row)
        ring_lay.addStretch()
        lay.addWidget(self.ring_wrap, 1)
        self.ring_wrap.hide()

        self.status = mk_label("", "muted", wrap=True)
        self.status.setMinimumHeight(20)
        self.status.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.status)
        self.detail = mk_label("", "muted", wrap=True)
        self.detail.setMinimumHeight(18)
        self.detail.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.detail)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        self.b_later = mk_btn(t("upd_later"), "ghost", self._later, icon="x", size=15)
        self.b_go = mk_btn(t("upd_now"), "primary", self._go_clicked, icon="bolt", size=16)
        btns.addStretch()
        btns.addWidget(self.b_later)
        btns.addWidget(self.b_go)
        lay.addLayout(btns)
        self.b_go.setDefault(True)

    # -- actions --
    def _set_go(self, key: str, icon: str):
        self.b_go.setText(t(key))
        self.b_go.setIcon(icons.button_icon("primary", icon, None, 16))

    def _show_notes(self):
        self.ring_wrap.hide()
        self.notes_title.show()
        self.notes.show()
        self.detail.setText("")

    def _later(self):
        if self._busy and self._job:
            self._job.cancel()          # cancel: the done signal closes the dialog, partial file is kept
            self.b_later.setEnabled(False)
            self.b_go.setEnabled(False)
            return
        self.reject()

    def _go_clicked(self):
        if self._busy:
            self._toggle_pause()
        else:
            self._start()

    def _toggle_pause(self):
        if not self._job or self._mode != "download":
            return
        if self._paused:
            self._paused = False
            self._job.resume()
            self.loader.set_spinning(True)
            self._set_go("upd_pause", "pause")
        else:
            self._paused = True
            self._job.pause()
            self.loader.set_spinning(False)
            self._set_go("upd_resume", "play")
        self._render()

    def _start(self):
        self._busy = True
        self._paused = False
        self._mode = "download"
        self._pct = 0.0
        self._done_b = 0
        self._total_b = self.info.size
        self._stats = {"state": "connecting"}
        self._set_go("upd_pause", "pause")
        self.b_go.setEnabled(True)
        self.b_later.setText(t("cancel"))
        self.b_later.setEnabled(True)
        self.notes_title.hide()
        self.notes.hide()
        self.ring_wrap.show()
        self.loader.reset()
        self.loader.set_spinning(True)
        self.loader.set_percent(0)
        self._render()
        self._job = _DownloadJob(self.info)
        self._job.progress.connect(self._progress)
        self._job.phase.connect(self._phase)
        self._job.stats.connect(self._on_stats)
        self._job.done.connect(self._downloaded)
        self._job.start()

    def _phase(self, ph):
        self._mode = ph
        self._pct = 0.0
        self.loader.set_percent(0)
        if ph != "download":
            if self._paused:
                self._paused = False
                self._job.resume()
                self.loader.set_spinning(True)
                self._set_go("upd_pause", "pause")
            self.b_go.setEnabled(False)
        else:
            self.b_go.setEnabled(True)
        self._render()

    def _progress(self, done, total):
        total = total or (self.info.size if self._mode == "download" else 0)
        self._done_b, self._total_b = done, total
        self._pct = done * 100 / total if total else 0.0
        self.loader.set_percent(self._pct if total else None)
        self._render()

    def _on_stats(self, st):
        self._stats = st or {}
        self._render()

    def _render(self):
        p = int(self._pct)
        if self._mode == "verify":
            self.status.setText(t("upd_verifying", p=p))
            self.detail.setText("")
            return
        if self._mode == "extract":
            self.status.setText(t("upd_extracting", p=p))
            self.detail.setText("")
            return
        st = "paused" if self._paused else self._stats.get("state", "connecting")
        pct = str(p) if self._total_b else "…"
        if st == "paused":
            self.status.setText(t("upd_paused", p=pct))
        elif st == "reconnecting":
            self.status.setText(t("upd_reconnecting"))
        elif st == "connecting" and not self._done_b:
            self.status.setText(t("upd_connecting"))
        else:
            self.status.setText(t("upd_downloading", p=pct))
        parts = []
        if self._total_b:
            parts.append(f"{fmt_mb(self._done_b)} / {fmt_mb(self._total_b)}")
        elif self._done_b:
            parts.append(fmt_mb(self._done_b))
        speed = float(self._stats.get("speed") or 0)
        if st == "downloading" and speed > 0:
            parts.append(fmt_speed(speed))
        eta = self._stats.get("eta")
        if st == "downloading" and eta is not None:
            parts.append(t("upd_eta", eta=fmt_eta(eta)))
        self.detail.setText("   |   ".join(parts))

    def _downloaded(self, path, err):
        self._busy = False
        self._paused = False
        self._mode = "download"
        if err:
            self._show_notes()
            self.b_later.setEnabled(True)
            self.b_later.setText(t("upd_later"))
            self.b_go.setEnabled(True)
            self._set_go("upd_retry", "bolt")
            if err == "cancelled":
                self.reject()
                return
            self.status.setText(t("upd_failed") + " - " + err_text(err))
            return
        sfx.play("success")
        self.loader.set_spinning(True)
        self.loader.set_percent(100)
        self.detail.setText("")
        self.b_go.setEnabled(False)
        self.status.setText(t("upd_launching"))
        try:
            updater.launch_installer(Path(path))
        except Exception as e:                       # installer did not start: keep the app open
            self._show_notes()
            self.b_later.setEnabled(True)
            self.b_later.setText(t("upd_later"))
            self.b_go.setEnabled(True)
            self._set_go("upd_retry", "bolt")
            self.status.setText(t("upd_failed") + f" - {e}")
            return
        self.accept()
        QTimer.singleShot(250, self._quit_app)

    def _quit_app(self):
        try:
            self.win.close()
        finally:
            QApplication.quit()

    def reject(self):
        if self._busy:
            return self._later()
        super().reject()


def show_update_dialog(win, info) -> None:
    dlg = UpdateDialog(win, info)
    g = win.geometry()
    dlg.move(g.center().x() - dlg.width() // 2, g.center().y() - dlg.height() // 2)
    dlg.exec()
