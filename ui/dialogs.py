import asyncio
import html
import threading
import time
from ui.cooldown_dialog import CooldownDialog
from ui.problem_dialog import explain, show_problems
from PySide6.QtCore import (QEasingCurve, QRectF, QTimer, QVariantAnimation, Qt, Signal)
from PySide6.QtGui import (QColor, QFontMetrics, QPainter)
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QPlainTextEdit, QVBoxLayout, QWidget)
from core.friendly import exc_key
from core.proxy_manager import proxy_manager
from ui.i18n import L, t
from ui.loader import Loader
from ui.services import (get_catalog, get_catalog_capped, invalidate_catalog, run_job, save_last_run)
from ui.sfx import sfx
from ui.theme import CYAN, GOLD, GREEN, RED, VIOLET, YELLOW, mk_btn, mk_label
from ui.widgets import Chip, GlowBar, IconBadge

STOP_GRACE_MS = 3500

_STAGE_PCT = {"connect": 12.0, "received": 62.0, "saving": 86.0, "cache": 96.0}
_STAGE_TXT = {"connect": "st_connect", "received": "st_received",
              "saving": "st_saving", "cache": "st_cache"}


def _fmt_dur(sec: float) -> str:
    s = int(max(0, sec))
    return f"{s // 3600:d}:{(s % 3600) // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:02d}:{s % 60:02d}"


class TaskOverlay(QWidget):
    ev = Signal(dict)
    stage = Signal(str)
    live = Signal(dict)

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.mode = None                 # None | "fetch" | "run"
        self.busy = False
        self.modal = True
        self._cd = None
        self._t0 = 0.0
        self._stop = threading.Event()
        self._worker_fut = None
        self._gen = 0
        self._refresh_cb = None
        self._wd = QTimer(self)
        self._wd.setSingleShot(True)
        self._wd.timeout.connect(self._force_finish)
        self._ptimer = QTimer(self)
        self._ptimer.setInterval(250)
        self._ptimer.timeout.connect(self._tick_progress)
        self._reset_data()
        self.ev.connect(self._on_event)
        self.stage.connect(self._on_stage)

        self._k = 1.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(340)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self._anim.valueChanged.connect(self._set_k)
        self._anim.finished.connect(self._anim_done)
        self._closing = False

        self.outer = outer = QVBoxLayout(self)
        outer.setContentsMargins(30, 24, 30, 30)
        outer.addStretch()
        self.card = card = QFrame()
        card.setObjectName("dialogCard")
        card.setFixedWidth(700)
        outer.addWidget(card, 0, Qt.AlignHCenter)
        outer.addStretch()

        lay = QVBoxLayout(card)
        lay.setContentsMargins(26, 20, 26, 20)
        lay.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(12)
        self.badge_holder = QHBoxLayout()
        head.addLayout(self.badge_holder)
        self.title = mk_label("", "h1")
        head.addWidget(self.title, 1)
        self.clock = mk_label("00:00", "mono")
        head.addWidget(self.clock)
        lay.addLayout(head)

        body = QHBoxLayout()
        body.setSpacing(22)
        self.loader = Loader(176, True)
        body.addWidget(self.loader, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(8)
        body.addLayout(col, 1)

        self.phase_lb = mk_label("", "phase")
        col.addWidget(self.phase_lb)
        self.status_lb = mk_label("", "muted", wrap=True)
        col.addWidget(self.status_lb)
        col.addSpacing(2)
        self.now_cap = mk_label(t("tk_now"), "h3")
        col.addWidget(self.now_cap)
        self.now_lb = mk_label("—", "questName", wrap=True)
        col.addWidget(self.now_lb)
        self.bar = GlowBar(10, CYAN, VIOLET)
        col.addWidget(self.bar)
        self.bar_txt = mk_label("", "muted")
        col.addWidget(self.bar_txt)
        chips = QHBoxLayout()
        chips.setSpacing(8)
        self.c_done = Chip("", "ok", "check-circle")
        self.c_skip = Chip("", "warn", "skip")
        self.c_fail = Chip("", "err", "x-circle")
        for c in (self.c_done, self.c_skip, self.c_fail):
            chips.addWidget(c)
        chips.addStretch()
        col.addLayout(chips)
        self.proc_lb = mk_label("", "muted")
        col.addWidget(self.proc_lb)
        col.addStretch()
        lay.addLayout(body)

        self.sum_lb = mk_label("", "h2", wrap=True)
        self.sum_lb.hide()
        lay.addWidget(self.sum_lb)
        self.sub_lb = mk_label("", "muted", wrap=True)
        self.sub_lb.hide()
        lay.addWidget(self.sub_lb)

        lay.addWidget(mk_label(t("tk_log").upper(), "h3"))
        self.log = QPlainTextEdit()
        self.log.setObjectName("log")
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(1200)
        self.log.setMinimumHeight(110)
        self.log.setMaximumHeight(190)
        self.log.setLayoutDirection(Qt.LeftToRight)
        opt = self.log.document().defaultTextOption()
        opt.setTextDirection(Qt.LeftToRight)
        self.log.document().setDefaultTextOption(opt)
        lay.addWidget(self.log)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        btns.addStretch()
        self.b_retry = mk_btn(t("tk_retry"), "ghost", self._retry, icon="refresh", size=15)
        self.b_stop = mk_btn(t("run_stop"), "stop", self._request_stop, icon="stop", size=14)
        self.b_close = mk_btn(t("tk_close"), "primary", self.close_overlay, icon="check", size=15)
        for b in (self.b_retry, self.b_stop, self.b_close):
            btns.addWidget(b)
        lay.addLayout(btns)

        self._clock = QTimer(self)
        self._clock.setInterval(500)
        self._clock.timeout.connect(self._tick)
        self._retry_fn = None
        self.hide()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.card.setFixedWidth(max(540, min(760, self.width() - 80)))

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(4, 5, 12, int(205 * self._k)))

    def _set_k(self, v):
        self._k = float(v)
        slide = int((1.0 - self._k) * 54)
        self.outer.setContentsMargins(30, 24 + slide, 30, max(0, 30 - slide))
        self.update()

    def _anim_done(self):
        if self._closing:
            self._closing = False
            self._clock.stop()
            self.hide()

    def _play(self, start, end):
        self._anim.stop()
        self._anim.setStartValue(float(start))
        self._anim.setEndValue(float(end))
        self._anim.start()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape and not self.busy:
            self.close_overlay()
        else:
            super().keyPressEvent(e)

    @property
    def active(self) -> bool:
        return self.busy

    def _reset_data(self):
        self.phase = ""
        self.quest = ""
        self.cur = self.tgt = 0
        self.done = self.skipped = self.failed = self.proc = 0
        self.expected = 0
        self.results: list[dict] = []
        self.errors: dict[str, int] = {}
        self._q_t0 = 0.0
        self._base_cur = 0.0
        self._base_t = 0.0
        self._disp = 0.0
        self._fetch_stage = ""
        self._ok_finish = False

    def _cooldown_show(self, left, limited=False):
        if self._stop.is_set():
            return
        if self._cd is None:          # once per wait; stays hidden if the user dismisses it
            self._cd = CooldownDialog(self.win, self._request_stop, limited, self._open_settings)
            self._cd.set_left(left)
            self.win._center_dialog(self._cd)
            self._cd.show()
        else:
            self._cd.set_left(left)

    def _open_settings(self):
        shell = self.win.stack.currentWidget()
        if hasattr(shell, "open_settings"):
            shell.open_settings()

    def _cooldown_close(self):
        if self._cd is not None:
            dlg, self._cd = self._cd, None
            if dlg.isVisible():
                dlg.finished.connect(dlg.deleteLater)
                dlg.reject()
            else:
                dlg.deleteLater()

    def _present(self, title, icon, color, show=True):
        self._reset_data()
        self.problems = []
        par = self.win
        if show:
            self.setGeometry(0, 50, par.width(), max(0, par.height() - 50))
        while self.badge_holder.count():
            it = self.badge_holder.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self.badge_holder.addWidget(IconBadge(icon, color, 40, 20))
        self.title.setText(title)
        self.phase_lb.setText("")
        self.status_lb.setText("")
        self.now_lb.setText("—")
        self.bar.set_fraction(0, 1)
        self.bar_txt.setText("")
        self.sum_lb.hide()
        self.sub_lb.hide()
        self.log.clear()
        self.loader.reset()
        self.loader.set_spinning(True)
        self.loader.set_percent(0.0)
        self.loader.set_caption("")
        self.b_retry.hide()
        self.b_close.hide()
        self.b_stop.setVisible(self.mode == "run")
        self.b_stop.setEnabled(True)
        self._refresh_counts()
        self._t0 = time.monotonic()
        self.clock.setText("00:00")
        self._clock.start()
        self.busy = True
        self.modal = bool(show)
        if not show:
            self._anim.stop()
            self._closing = False
            self.hide()
            return
        self._closing = False
        self._anim.stop()
        self._set_k(0.0)
        self.show()
        self.raise_()
        self._play(0.0, 1.0)
        for n in ("toast", "grip"):
            w = getattr(par, n, None)
            if w is not None:
                w.raise_()
        self.setFocus()

    def close_overlay(self):
        if self.busy:
            return
        self._anim.stop()
        self._closing = True
        self._play(self._k, 0.0)

    def _tick(self):
        el = time.monotonic() - self._t0
        self.clock.setText(_fmt_dur(el))
        if self.mode == "fetch" and self.busy and self._fetch_stage == "connect":
            self.loader.set_percent(min(55.0, 12.0 + el * 7.0))

    def _log(self, text, color="#B5C2D6"):
        ts = time.strftime("%H:%M:%S")
        self.log.appendHtml(
            f'&lrm;<span style="color:#55627A">[{ts}]</span> '
            f'<span style="color:{color}">{html.escape(str(text))}</span>')

    def _refresh_counts(self):
        self.c_done.set(f"{t('done')}  {self.done}")
        self.c_skip.set(f"{t('skipped')}  {self.skipped}")
        self.c_fail.set(f"{t('failed')}  {self.failed}")
        self.proc_lb.setText(t("tk_processed", a=self.proc, b=self.expected) if self.expected else "")
        for c in (self.c_done, self.c_skip, self.c_fail):
            c.setVisible(self.mode == "run")
        self.now_cap.setVisible(self.mode == "run")
        self.now_lb.setVisible(self.mode == "run")
        self.bar.setVisible(self.mode == "run")
        self.bar_txt.setVisible(self.mode == "run")

    def fetch(self, token, uid, force=True, on_done=None):
        if self.busy:
            self.win.toast.show_msg(t("tk_busy"), "warn")
            return
        self.mode = "fetch"
        self._present(t("tk_fetch_title"), "refresh", CYAN)
        self._refresh_counts()
        self.status_lb.setText(t("st_connect"))
        self._fetch_stage = "connect"
        self.loader.set_percent(6.0)
        self._log(t("st_connect"), "#8FA0B8")
        self._retry_fn = lambda: self.fetch(token, uid, True, on_done)
        self._fetch_cb = on_done
        self.win.bridge.submit(get_catalog(token, uid, force, on_stage=self.stage.emit),
                               lambda r, e: self._fetch_done(r, e))

    def _on_stage(self, name):
        if self.mode != "fetch" or not self.busy:
            return
        self._fetch_stage = name
        self.status_lb.setText(t(_STAGE_TXT.get(name, "st_connect")))
        self.loader.set_percent(_STAGE_PCT.get(name, 50.0))
        self._log(t(_STAGE_TXT.get(name, "st_connect")), "#8FA0B8")

    def _fetch_done(self, res, exc):
        self.busy = False
        self._clock.stop()
        self.b_stop.hide()
        self.b_close.show()
        ok = (not exc) and res and res.get("ok")
        if not ok:
            key = exc_key(exc) if exc else (res or {}).get("key", "err_unknown")
            self.loader.set_spinning(False)
            self.loader.set_percent(None)
            self.loader.set_caption(t("tk_failed"))
            self.status_lb.setText("")
            self.sum_lb.setText(t("tk_failed"))
            self.sum_lb.show()
            self.sub_lb.setText(t(key))
            self.sub_lb.setStyleSheet(f"color:{RED};")
            self.sub_lb.show()
            self._log(t(key), RED)
            self.b_retry.show()
            return
        qs = res["quests"]
        cnt = {"video": 0, "play": 0, "achievement": 0}
        ready = 0
        for q in qs:
            if q["group"] in cnt:
                cnt[q["group"]] += 1
            ready += 1 if q["runnable"] else 0
        self.loader.set_spinning(False)
        self.loader.set_percent(100.0)
        self.loader.set_caption(t("tk_ok"))
        self.status_lb.setText("")
        self.sum_lb.setText(t("tk_fetch_done", n=len(qs)))
        self.sub_lb.setStyleSheet(f"color:{GREEN};")
        line = t("tk_breakdown", v=cnt["video"], p=cnt["play"], a=cnt["achievement"], r=ready)
        self.sub_lb.setText(line)
        self.sum_lb.show()
        self.sub_lb.show()
        self._log(t("tk_fetch_done", n=len(qs)), GREEN)
        self._log(line, CYAN)
        if res.get("error"):
            self._log(t(res["error"]) + " — " + t("lib_showing_saved"), YELLOW)
        if self._fetch_cb:
            try:
                self._fetch_cb(res)
            except RuntimeError:
                pass

    def run(self, token, uid, ids, groups, use_proxy, pct_before, on_done=None, on_refresh=None,
            modal=True):
        if self.busy:
            self.win.toast.show_msg(t("tk_busy"), "warn")
            return
        self.mode = "run"
        self._present(t("tk_run_title"), "bolt", GOLD, show=modal)
        self.expected = len(ids)
        self._wd.stop()
        self._gen += 1
        gen = self._gen
        self._stop = stop = threading.Event()
        self._token, self._uid, self._pct_before = token, uid, pct_before
        self._run_cb = on_done
        self._refresh_cb = on_refresh
        self._run_started = time.time()
        sfx.play("run_start")
        self._refresh_counts()
        self.status_lb.setText(t("st_starting"))
        self._log(t("tk_selected", n=len(ids)), "#8FA0B8")

        px = None
        if use_proxy:
            px = proxy_manager.get_assignment(uid)
            if not px:
                px, _ = proxy_manager.auto_assign(uid)
            if not px:
                self.win.toast.show_msg(t("no_proxy_avail"), "warn")
                use_proxy = False
        if use_proxy:
            self._log(f"{t('running_with_proxy')}: {proxy_manager.describe_user(uid)}", "#A58BFF")
        else:
            self._log(t("running_direct"), "#A58BFF")

        def emit(ev, g=gen):
            if g == self._gen:
                self.ev.emit(ev)

        prev = self._worker_fut

        async def job():
            if prev is not None and not prev.done():
                try:
                    await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(prev)), 8.0)
                except Exception:
                    pass
            return await run_job(token, uid, "selected", use_proxy, L(), emit, stop.is_set,
                                 only_ids=set(ids), groups=set(groups))

        self._worker_fut = self.win.bridge.submit(
            job(), lambda r, e, g=gen: self._run_done(r, e, g))

    def _request_stop(self):
        self._cooldown_close()
        if self.busy and self.mode == "run" and not self._stop.is_set():
            self._stop.set()
            self.b_stop.setEnabled(False)
            self.status_lb.setText(t("stopping"))
            self._log(t("stopping"), YELLOW)
            self._wd.start(STOP_GRACE_MS)

    def _sync_progress(self, cur, reset=False):
        self._base_cur = float(cur)
        self._base_t = time.monotonic()
        self._disp = float(cur) if reset else max(self._disp, float(cur))

    def _tick_progress(self):
        if not (self.busy and self.mode == "run" and self.quest and self.tgt and not self._stop.is_set()):
            return
        el = min(time.monotonic() - self._base_t, 25.0)
        val = min(float(self.tgt) - 1.0, self._base_cur + el)
        val = max(self._disp, val, 0.0)
        if int(val) == int(self._disp):
            return
        self._disp = val
        self.bar.set_fraction(val / self.tgt, 300)
        self.bar_txt.setText(f"{int(val)} / {self.tgt}s")
        self._update_ring()

    def _update_ring(self):
        if not self.busy or self.mode != "run":
            return
        frac = min(1.0, max(self.cur, self._disp) / self.tgt) if self.tgt else 0.0
        if self.expected:
            pct = min(99.0, (self.proc + frac) / self.expected * 100.0)
            self.loader.set_percent(pct)
        self.loader.set_caption(f"{self.proc}/{self.expected}" if self.expected else "")
        self.live.emit({"type": "tick", "name": self.quest, "frac": frac,
                        "proc": self.proc, "expected": self.expected,
                        "done": self.done, "skipped": self.skipped, "failed": self.failed,
                        "cur": max(self.cur, self._disp), "tgt": self.tgt})

    def _on_event(self, ev):
        if self.mode != "run" or not self.busy:
            return
        tp = ev.get("type")
        if tp in ("status", "status_force"):
            self.status_lb.setText(ev.get("msg", ""))
            if ev.get("msg"):
                self._log(ev["msg"], "#8FA0B8")
        elif tp == "cooldown":
            self._cooldown_show(ev.get("left", 0), ev.get("limited", False))
            return
        elif tp == "cooldown_end":
            self._cooldown_close()
            return
        elif tp == "countdown":
            self.status_lb.setText(ev.get("msg", ""))
        elif tp == "phase":
            self.phase = ev.get("label", "")
            self.phase_lb.setText(self.phase)
            self._log("── " + self.phase, GOLD)
        elif tp == "phase_done":
            self.status_lb.setText(ev.get("msg", ""))
        elif tp == "quest_start":
            self.quest = ev.get("name", "")
            self.cur = ev.get("current", 0)
            self.tgt = ev.get("target", 0)
            self._q_t0 = time.monotonic()
            sfx.play("quest_start")
            self._sync_progress(self.cur, reset=True)
            self._ptimer.start()
            self.now_lb.setText(self.quest or "—")
            self.status_lb.setText(t("quest_running"))
            self.bar.set_fraction(self.cur / self.tgt if self.tgt else 0, 240)
            self.bar_txt.setText(f"{self.cur} / {self.tgt}s" if self.tgt else "")
            self._log("› " + self.quest, CYAN)
            self.live.emit({"type": "start", "name": self.quest, "cur": self.cur, "tgt": self.tgt})
        elif tp == "quest_progress":
            self.cur = ev.get("current", 0)
            self.tgt = ev.get("target", 1)
            self._sync_progress(self.cur)
            shown = max(self.cur, self._disp)
            self.bar.set_fraction(shown / self.tgt if self.tgt else 0, 260)
            self.bar_txt.setText(f"{int(shown)} / {self.tgt}s")
        elif tp == "quest_almost_done":
            self.status_lb.setText(f"{ev.get('remaining', 0)}s")
        elif tp == "quest_end":
            r = ev.get("result", "")
            name = ev.get("name") or self.quest
            secs = (time.monotonic() - self._q_t0) if self._q_t0 else 0.0
            sfx.play({"done": "quest_done", "skipped": "quest_skip", "failed": "quest_fail"}.get(r, "quest_skip"))
            if r == "done":
                self.done += 1
                self._log("● " + name + " — " + t("done"), GREEN)
            elif r == "skipped":
                self.skipped += 1
                if ev.get("reason"):
                    self.problems.append(f"{name}: {explain(ev['reason'])}")
                self._log("● " + name + " — " + t("skipped"), YELLOW)
            elif r == "failed":
                self.failed += 1
                self.problems.append(f"{name}: {explain(ev.get('reason'))}")
                self._log("● " + name + " — " + t("failed"), RED)
            self.results.append({"name": name, "result": r, "secs": int(secs)})
            self.proc += 1
            self.live.emit({"type": "end", "name": name, "result": r, "proc": self.proc,
                            "expected": self.expected})
            self.quest = ""
            self._ptimer.stop()
            self._base_cur = self._disp = 0.0
            self.cur = self.tgt = 0
            self.now_lb.setText("—")
            self.bar.set_fraction(0, 200)
            self.bar_txt.setText("")
        elif tp == "log_error":
            key = ev.get("key") or "err_unknown"
            self.errors[key] = self.errors.get(key, 0) + 1
            self.problems.append(t(key))
            self._log(f"{t('error_prefix')}: {t(key)}", RED)
        elif tp == "log_info":
            self._log(t(ev.get("key") or "info_no_quests"), YELLOW)
        self._refresh_counts()
        self._update_ring()

    def _run_done(self, _res, exc, gen=None):
        if gen is not None and gen != self._gen:
            return
        self._wd.stop()
        stopped = self._stop.is_set()
        if exc:
            key = exc_key(exc)
            self.errors[key] = self.errors.get(key, 0) + 1
            self._log(f"{t('running_failed')}: {t(key)}", RED)
            self.problems.append(t(key))
        self._ok_finish = not exc and not stopped
        self.b_stop.hide()
        self.loader.set_caption("")
        self.phase_lb.setText("")
        self.now_lb.setText("—")
        invalidate_catalog(self._uid)
        if stopped or exc:
            self.status_lb.setText("")
            self._finish(exc, stopped, None)
            self._refresh_bg(self._gen)
            return
        self.status_lb.setText(t("st_updating"))
        self.win.bridge.submit(get_catalog_capped(self._token, self._uid),
                               lambda r, e, g=self._gen: self._after_refresh(r, exc, stopped, g))

    def _after_refresh(self, res, exc, stopped, gen):
        if gen != self._gen:
            return
        self._finish(exc, stopped, res)

    def _force_finish(self):
        if not (self.busy and self.mode == "run" and self._stop.is_set()):
            return
        self._gen += 1
        self.b_stop.hide()
        self.loader.set_caption("")
        self.phase_lb.setText("")
        self.now_lb.setText("—")
        self.status_lb.setText("")
        invalidate_catalog(self._uid)
        self._finish(None, True, None)
        self._refresh_bg(self._gen)

    def _refresh_bg(self, gen):
        self.win.bridge.submit(get_catalog_capped(self._token, self._uid),
                               lambda r, e, g=gen: self._bg_refreshed(r, g))

    def _bg_refreshed(self, res, gen):
        cb = self._refresh_cb
        if gen != self._gen or self.busy or cb is None or not (res and res.get("ok")):
            return

        def apply():
            try:
                cb(res)
            except RuntimeError:
                pass
        QTimer.singleShot(150, apply)

    def _finish(self, exc, stopped, res):
        self._cooldown_close()
        if self.problems and not stopped:
            lines, self.problems = self.problems, []
            QTimer.singleShot(400, lambda: show_problems(self.win, lines))
        pct_after = None
        if res and res.get("ok"):
            pct_after = self._pcts(res["quests"])
        before = self._pct_before or {}
        a, b = before.get("all"), (pct_after or {}).get("all")
        secs = time.monotonic() - self._t0

        data = {
            "ts": time.time(), "secs": int(secs), "stopped": stopped, "failed_run": bool(exc),
            "requested": self.expected, "done": self.done, "skipped": self.skipped,
            "failed": self.failed, "processed": self.proc,
            "errors": self.errors, "results": self.results[-60:],
            "pct_before": before, "pct_after": pct_after or before,
        }
        self.win.bridge.submit(save_last_run(self._uid, data))

        self.busy = False
        self._clock.stop()
        self.b_close.show()
        self.loader.set_spinning(False)
        if exc:
            self.loader.set_percent(None)
            self.loader.set_caption(t("tk_failed"))
            head, col = t("running_failed"), RED
        elif stopped:
            self.loader.set_percent(float(min(99, int(self.proc / self.expected * 100))) if self.expected else 0.0)
            self.loader.set_caption(t("tk_stopped"))
            head, col = t("tk_stopped"), YELLOW
        else:
            self.loader.set_percent(100.0)
            self.loader.set_caption(t("tk_ok"))
            head, col = t("run_finished"), GREEN
        self.status_lb.setText("")
        self.sum_lb.setText(f"{head}  —  {t('done')} {self.done} • {t('skipped')} {self.skipped} • "
                            f"{t('failed')} {self.failed}")
        self.sum_lb.setStyleSheet(f"color:{col};")
        parts = [f"{t('tk_took')}: {_fmt_dur(secs)}"]
        if a is not None and b is not None:
            parts.append(t("tk_pct_final", a=a, b=b))
        parts.append(t("tk_no_errors") if not self.errors else
                     f"{t('tk_errors')}: " + " • ".join(f"{t(k)} ×{n}" for k, n in self.errors.items()))
        self.sub_lb.setText("\n".join(parts))
        self.sub_lb.setStyleSheet(f"color:{'#8FA0B8' if not self.errors else YELLOW};")
        self.sum_lb.show()
        self.sub_lb.show()

        self._log("★ " + head, GOLD)
        for r in self.results:
            c = {"done": GREEN, "skipped": YELLOW, "failed": RED}.get(r["result"], "#B5C2D6")
            self._log(t("tk_result_line", name=r["name"], res=t(r["result"]) if r["result"] in
                        ("done", "skipped", "failed") else r["result"]), c)
        if exc:
            sfx.play("error")
        elif stopped:
            sfx.play("run_stopped")
        elif self.done:
            sfx.play("run_complete")
        else:
            sfx.play("quest_skip")
        if self.done and not exc and not stopped:
            self.win.confetti.celebrate()
        if self._run_cb:
            try:
                self._run_cb(res, data)
            except RuntimeError:
                pass

    @staticmethod
    def _pcts(quests):
        from core.quest_info import stats_from_quests
        st = stats_from_quests(quests)

        def pc(d, tot):
            return int(round(d / tot * 100)) if tot else 0
        return {"all": pc(sum(st[f"{k}_done"] for k in ("video", "play", "ach")),
                          sum(st[f"{k}_total"] for k in ("video", "play", "ach"))),
                "video": pc(st["video_done"], st["video_total"]),
                "play": pc(st["play_done"], st["play_total"]),
                "achievement": pc(st["ach_done"], st["ach_total"])}

    def _retry(self):
        fn = self._retry_fn
        self.busy = False
        if fn:
            fn()

    def force_stop(self):
        self._stop.set()
