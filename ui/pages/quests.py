import time
from PySide6.QtCore import (QPoint, QRectF, QTimer, Qt, Signal)
from PySide6.QtGui import (QColor, QLinearGradient, QPainter, QPainterPath, QPen)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QButtonGroup, QFrame, QHBoxLayout, QLineEdit,
                               QMenu, QPushButton, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)
from core.orbs import fmt_orbs, is_orbs_only, orbs_summary, quest_orbs
from ui.dialogs import TaskOverlay
from ui.effects import cascade
from ui.glowbtn import GlowButton
from ui.i18n import t
from ui.loader import Loader
from ui import icons
from ui.quest_list import (ACCENT, FIN_HOLD, FIN_OUT, QuestDelegate, QuestModel, QuestView)
from ui.problem_dialog import show_problems
from ui.safety_dialogs import confirm_orbs_hoarding
from ui.services import check_orbs_balance, peek_catalog
from ui.theme import CYAN, GOLD, GREEN, YELLOW, mk_label
from ui.widgets import IconBadge, Toggle, mk_panel, page_header, section_title

GROUPS = ("video", "play", "achievement")
TABS = (("ready", "qp_tab_ready"), ("running", "qp_tab_running"),
        ("done", "qp_tab_done"), ("expired", "qp_tab_expired"))
TYPE_OPTS = (("video", "video", "f_video"), ("play", "gamepad", "f_play"),
             ("achievement", "trophy", "f_ach"))
RESULT_HOLD = 2.6
HERO_DONE_MS = 4800

_QSS = """
QLineEdit#qpSearch { font-size: 14px; padding: 7px 14px; }
"""


class _KeepOpenMenu(QMenu):

    def mouseReleaseEvent(self, e):
        a = self.actionAt(e.position().toPoint())
        if a is not None and a.isEnabled() and not a.isSeparator() and a.property("keep"):
            a.trigger()
            return
        super().mouseReleaseEvent(e)


def _ease_in(k):
    return k * k


def section_stats(quests, groups) -> dict:
    st = {"total": 0, "done": 0, "ready": 0, "running": 0, "expired": 0, "active": 0}
    for q in quests:
        if q.get("group") not in groups:
            continue
        st["total"] += 1
        s = q.get("state")
        if s == "completed":
            st["done"] += 1
            st["active"] += 1
        elif s == "expired":
            st["expired"] += 1
        else:
            st["active"] += 1
            if s == "enrolled":
                st["running"] += 1
            if q.get("runnable"):
                st["ready"] += 1
    st["pct"] = int(round(st["done"] / st["active"] * 100)) if st["active"] else 0
    return st


def _clear_layout(lay):
    while lay.count():
        it = lay.takeAt(0)
        w = it.widget()
        if w is not None:
            w.hide()
            w.deleteLater()
        elif it.layout() is not None:
            _clear_layout(it.layout())


class QuestsPage(QWidget):
    statsChanged = Signal()

    def __init__(self, account, win):
        super().__init__()
        self.win, self.account = win, account
        self._all: list[dict] = []
        self._loaded = False
        self._peeking = False
        self._fetched_at = 0.0
        self._tab = "ready"
        self.live: dict[str, dict] = {}
        self._run_active = False
        self._preflight_busy = False
        self._stopping = False
        self._cur_qid: str | None = None
        self._proc = self._expected = 0
        self._gained = 0
        self._hero_mode = "idle"           # idle | running | finished
        self.selected: set[str] = set()
        self.orbs_only = False
        self.types: set[str] = set()
        self._hero_done_n = 0
        self._fetched_late = None
        self.setStyleSheet(_QSS)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(10)

        self.b_fetch = GlowButton(t("qp_refresh"), "glass", icon="refresh", px=13, h=34, pad=16)
        self.b_fetch.clicked.connect(self._fetch)
        self.header = page_header(t("nav_quests"), account["username"], [self.b_fetch])
        lay.addWidget(self.header)

        self.hero = mk_panel(GOLD, 0.40)
        self.hero.setFixedHeight(104)
        hh = QHBoxLayout(self.hero)
        hh.setContentsMargins(26, 8, 18, 8)
        hh.setSpacing(14)
        hc = QVBoxLayout()
        hc.setSpacing(3)
        hc.addStretch()
        self.hero_title = mk_label("", None)
        self.hero_title.setStyleSheet("font-size:23px; font-weight:800; color:#FFFFFF;")
        self.hero_title.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        hc.addWidget(self.hero_title)
        self.hero_sub = mk_label("", None)
        self.hero_sub.setTextFormat(Qt.RichText)
        self.hero_sub.setStyleSheet("font-size:14px; color:#C4CAE4;")
        self.hero_sub.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        hc.addWidget(self.hero_sub)
        self.hero_pick = mk_label("", None)
        self.hero_pick.setTextFormat(Qt.RichText)
        self.hero_pick.setStyleSheet("font-size:14px; color:#E6EAFB;")
        self.hero_pick.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        hc.addWidget(self.hero_pick)
        hc.addStretch()
        hh.addLayout(hc, 1)
        self.hero_ring = Loader(84, False)
        self.hero_ring.set_percent(0.0)
        hh.addWidget(self.hero_ring, 0, Qt.AlignVCenter)
        self.b_run_all = GlowButton("", "gold", icon="bolt", px=15, h=42, pad=22, min_w=230, radius=12)
        self.b_run_all.clicked.connect(self._hero_clicked)
        hh.addWidget(self.b_run_all, 0, Qt.AlignVCenter)
        lay.addWidget(self.hero)

        self.tools = QWidget()
        tl = QHBoxLayout(self.tools)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(8)
        self.g_tab = QButtonGroup(self)
        self.g_tab.setExclusive(True)
        self.tab_btns: dict[str, QPushButton] = {}
        for key, lab in TABS:
            b = GlowButton("", "tab", px=13, h=34, pad=16)
            b.setCheckable(True)
            b.setProperty("key", key)
            self.g_tab.addButton(b)
            self.tab_btns[key] = b
            tl.addWidget(b)
        self.tab_btns["ready"].setChecked(True)
        self.tab_btns["expired"].hide()
        self.g_tab.buttonClicked.connect(self._on_tab)
        self.b_orbs = GlowButton(t("qp_orbs_only"), "tab", icon="bolt", px=13, h=34, pad=16)
        self.b_orbs.setCheckable(True)
        self.b_orbs.setToolTip(t("qp_orbs_only_tip"))
        self.b_orbs.clicked.connect(self._on_orbs_only)
        tl.addWidget(self.b_orbs)
        self.b_filter = GlowButton(t("qp_filter"), "glass", icon="sliders", px=13, h=34, pad=16)
        self.b_filter.clicked.connect(self._open_filter)
        tl.addWidget(self.b_filter)
        tl.addStretch()
        tl.addWidget(mk_label(t("q_use_proxy"), "muted"))
        self.toggle = Toggle(True)
        tl.addWidget(self.toggle)
        lay.addWidget(self.tools)

        self.selbar = QWidget()
        sl = QHBoxLayout(self.selbar)
        sl.setContentsMargins(4, 0, 4, 0)
        sl.setSpacing(10)
        self.search = QLineEdit()
        self.search.setObjectName("qpSearch")
        self.search.setPlaceholderText(t("qp_search"))
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(180)
        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(120)
        self._debounce.timeout.connect(self._render_list)
        self.search.textChanged.connect(lambda _t: self._debounce.start())
        sl.addWidget(self.search, 1)
        self.b_sel_all = GlowButton(t("qp_sel_all"), "glass", icon="check", px=12, h=32, pad=14)
        self.b_sel_all.clicked.connect(self._select_all)
        self.b_sel_none = GlowButton(t("qp_sel_none"), "glass", icon="x", px=12, h=32, pad=14)
        self.b_sel_none.clicked.connect(self._select_none)
        sl.addWidget(self.b_sel_all)
        sl.addWidget(self.b_sel_none)
        lay.addWidget(self.selbar)

        self.listwrap = mk_panel()
        wl = QVBoxLayout(self.listwrap)
        wl.setContentsMargins(10, 8, 10, 8)
        self.stack = QStackedWidget()
        wl.addWidget(self.stack)

        self.model = QuestModel()
        self.view = QuestView()
        self.view.setObjectName("qlist")
        self.view.setModel(self.model)
        self.delegate = QuestDelegate(self.live, self.view)
        self.delegate.busy = lambda: self._run_active
        self.delegate.selected = self.selected
        self.delegate.show_checks = lambda: self._tab == "ready" and not self._run_active
        self.view.setItemDelegate(self.delegate)
        self.view.setFrameShape(QFrame.NoFrame)
        self.view.setStyleSheet("QListView#qlist { background: transparent; border: none; outline: 0; }")
        self.view.setSelectionMode(QAbstractItemView.NoSelection)
        self.view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.view.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.view.setUniformItemSizes(False)
        self.view.setMouseTracking(True)
        self.view.viewport().setMouseTracking(True)
        self.view.viewport().setAutoFillBackground(False)
        self.view.verticalScrollBar().setSingleStep(32)
        self.view.actionRequested.connect(self._on_action)
        self.stack.addWidget(self.view)

        self.msg = QWidget()
        self.msg_lay = QVBoxLayout(self.msg)
        self.stack.addWidget(self.msg)

        load = QWidget()
        ll = QVBoxLayout(load)
        ll.addStretch()
        ll.addWidget(Loader(72), 0, Qt.AlignHCenter)
        ll.addStretch()
        self.stack.addWidget(load)
        self.stack.setCurrentIndex(2)
        lay.addWidget(self.listwrap, 1)

        self._fx = QTimer(self)
        self._fx.setInterval(33)
        self._fx.timeout.connect(self._fx_tick)

        self.win.overlay.live.connect(self._on_live)

        self._update_tabs()
        self._update_hero()
        self._update_selbar()

        self._age_timer = QTimer(self)
        self._age_timer.setInterval(30_000)
        self._age_timer.timeout.connect(self.model.touch_all)
        self._age_timer.start()

        self._shine = QTimer(self)
        self._shine.setInterval(40)
        self._shine.timeout.connect(self._shine_tick)

    def showEvent(self, e):
        super().showEvent(e)
        self._shine.start()

    def hideEvent(self, e):
        super().hideEvent(e)
        self._shine.stop()

    def _shine_tick(self):
        if QApplication.activeWindow() is not None and self.stack.currentIndex() == 0 \
                and self._tab == "ready" and not self._run_active:
            self.view.viewport().update()

    def play_in(self):
        cascade([self.header, self.hero, self.tools, self.listwrap], 0, 60)
        self.ensure_loaded()

    def ensure_loaded(self):
        if self._peeking:
            return
        self._peeking = True
        QTimer.singleShot(8000, self, self._peek_watchdog)
        self.win.bridge.submit(peek_catalog(self.account["user_id"]), self._on_peek)

    def _peek_watchdog(self):
        if self._peeking and not self._loaded:
            self._peeking = False
            self._show_message("layers", CYAN, t("q_not_fetched"), fetch=True)

    def _on_peek(self, res, exc):
        self._peeking = False
        try:
            if not exc and res and res.get("ok"):
                if not self._loaded or (res.get("fetched_at") or 0) > self._fetched_at:
                    if not self._run_active:
                        self._apply(res)
                    elif not self._loaded:
                        self._show_message("layers", CYAN, t("q_not_fetched"), fetch=True)
            elif not self._loaded:
                self._show_message("layers", CYAN, t("q_not_fetched"), fetch=True)
        except RuntimeError:
            raise
        except Exception:
            self._loaded = False
            self._all = []
            self._show_message("layers", CYAN, t("q_not_fetched"), fetch=True)

    def refresh_silent(self):
        self._peeking = False
        self.ensure_loaded()

    def _overlay(self) -> TaskOverlay:
        return self.win.overlay

    def _fetch(self):
        if self._run_active:
            self.win.toast.show_msg(t("tk_busy"), "warn")
            return
        self._overlay().fetch(self.account["token"], self.account["user_id"], True,
                              on_done=self._fetched)

    def _fetched(self, res):
        if res and res.get("ok") and not self._run_active:
            self._apply(res)
            self.statsChanged.emit()
        elif res and res.get("ok"):
            self._fetched_late = res

    def _filtered(self) -> bool:
        return self.orbs_only or bool(self.types)

    def _pass(self, q) -> bool:
        return (not self.orbs_only or is_orbs_only(q)) and (not self.types or q["group"] in self.types)

    def _flt_text(self, key, lab):
        return ("✓   " if key in self.types else "      ") + t(lab)

    def _open_filter(self):
        m = _KeepOpenMenu(self)
        m.setLayoutDirection(self.layoutDirection())
        for key, ic, lab in TYPE_OPTS:
            act = m.addAction(icons.button_icon("ghost", ic, None, 16), self._flt_text(key, lab))
            act.setProperty("keep", True)
            act.triggered.connect(lambda _=False, k=key, a=act, l=lab: self._toggle_type(k, a, l))
        m.addSeparator()
        clr = m.addAction(t("qp_filter_clear"))
        clr.triggered.connect(self._clear_types)
        m.exec(self.b_filter.mapToGlobal(QPoint(0, self.b_filter.height() - 6)))

    def _toggle_type(self, key, act, lab):
        self.types.symmetric_difference_update({key})
        act.setText(self._flt_text(key, lab))
        self._filter_changed()

    def _clear_types(self):
        self.types.clear()
        self._filter_changed()

    def _filter_changed(self):
        n = len(self.types)
        self.b_filter.setText(f"{t('qp_filter')} · {n}" if n else t("qp_filter"))
        self.b_filter.set_kind("gold" if n else "glass")
        self._prune_selected()
        self._render()

    def _ready_list(self) -> list[dict]:
        return [q for q in self._all if q["group"] in GROUPS and q["runnable"]
                and q["state"] != "completed" and self._pass(q)]

    def _orbs_of(self, ids) -> int:
        return sum(quest_orbs(q) for q in self._all if q["id"] in ids)

    def _prune_selected(self):
        ready = {q["id"] for q in self._ready_list()}
        self.selected.intersection_update(ready)

    def _sel_changed(self):
        self._update_hero()
        self._update_selbar()
        self.view.viewport().update()

    def _select_all(self):
        if self._run_active:
            return
        self.selected.update(q["id"] for q in self.model.items if self.delegate.can_select(q))
        self._sel_changed()

    def _select_none(self):
        self.selected.clear()
        self._sel_changed()

    def _on_orbs_only(self, _c=False):
        self.orbs_only = self.b_orbs.isChecked()
        self._prune_selected()
        self._render()

    def _update_selbar(self):
        pick = (self._tab == "ready" and self._loaded and not self._run_active
                and bool(self._ready_list()))
        self.b_sel_all.setVisible(pick)
        self.b_sel_none.setVisible(pick)
        self.b_sel_none.setEnabled(bool(self.selected))

    def _hero_clicked(self):
        if self._run_active:
            self._stop_run()
        else:
            self._run_all()

    def _run_all(self):
        self._prune_selected()
        ids = set(self.selected) or {q["id"] for q in self._ready_list()}
        if not ids:
            self.win.toast.show_msg(t("q_none_run"), "warn")
            return
        self._run_ids(ids)

    def _on_action(self, action, qid):
        if action == "toggle":
            if not self._run_active:
                self.selected.symmetric_difference_update({qid})
                self._sel_changed()
        elif action == "stop":
            self._stop_run()
        elif action == "run":
            self._run_ids({qid})

    def _stop_run(self):
        ov = self._overlay()
        if self._run_active and not self._stopping:
            self._stopping = True
            ov._request_stop()
            self._update_hero()

    def _run_ids(self, ids):
        if not ids:
            self.win.toast.show_msg(t("lib_pick_first"), "warn")
            return
        if self._overlay().active or self._run_active or self._preflight_busy:
            self.win.toast.show_msg(t("tk_busy"), "warn")
            return
        self._preflight(set(ids))

    def _preflight(self, ids):
        """Check the Orbs balance before any automation starts."""
        self._preflight_busy = True
        self.win.toast.show_msg(t("ob_checking"), "info", 1800)
        self.win.bridge.submit(
            check_orbs_balance(self.account["token"], self.account["user_id"],
                               self.toggle.isChecked()),
            lambda res, exc, i=ids: self._preflight_done(i, res, exc))

    def _preflight_done(self, ids, res, exc):
        self._preflight_busy = False
        if res and res.get("key") == "token_invalid":
            show_problems(self.win, [t("err_401")])
            return
        if res and res.get("blocked_until"):
            show_problems(self.win, [t("as_stop", d=res["blocked_until"])])
            return
        if exc or not res or not res.get("ok"):
            # Can't verify (network/endpoint hiccup): don't block the run, but say so.
            self.win.toast.show_msg(t("ob_check_failed"), "warn", 3200)
        elif res.get("hoarding"):
            if not confirm_orbs_hoarding(self.win, res["balance"]):
                return
        self._start_run(ids)

    def _start_run(self, ids):
        if self._overlay().active or self._run_active:
            self.win.toast.show_msg(t("tk_busy"), "warn")
            return
        ids = set(ids)
        self.selected.clear()
        groups = {q["group"] for q in self._all if q["id"] in ids and q["group"] != "other"}
        before = TaskOverlay._pcts(self._all)
        now = time.monotonic()
        self.live.clear()
        for qid in ids:
            self.live[qid] = self._new_entry("queued", now)
        self._run_active = True
        self._stopping = False
        self._cur_qid = None
        self._proc, self._expected, self._gained = 0, len(ids), 0
        self._hero_mode = "running"
        self._run_t0 = time.monotonic()
        self._fetched_late = None
        self._overlay().run(self.account["token"], self.account["user_id"], ids, groups,
                            self.toggle.isChecked(), before, on_done=self._run_done,
                            on_refresh=self._fetched, modal=False)
        if not self._overlay().active:
            self._abort_run()
            return
        self._render_list()
        self._update_tabs()
        self._update_hero()
        self._fx_start()

    def _abort_run(self):
        self.live.clear()
        self._run_active = False
        self._hero_mode = "idle"
        self._render_list()
        self._update_tabs()
        self._update_hero()

    @staticmethod
    def _new_entry(status, now):
        return {"status": status, "pct": 0.0, "disp": 0.0, "cur": 0.0, "tgt": 0, "shock": None, "t_fin": None,
                "t_end": None, "collapse": 1.0, "alpha": 1.0, "t0": now}

    def _resolve(self, name):
        cand = [q["id"] for q in self._all
                if q["id"] in self.live and self.live[q["id"]]["status"] == "queued"]
        for qid in cand:
            q = next((x for x in self._all if x["id"] == qid), None)
            if q and q["name"] == name:
                return qid
        return cand[0] if cand else None

    def _find(self, qid):
        return next((q for q in self._all if q["id"] == qid), None)

    def _on_live(self, ev):
        if not self._run_active:
            return
        now = time.monotonic()
        tp = ev.get("type")
        if tp == "start":
            qid = self._resolve(ev.get("name", ""))
            if qid is None:
                return
            e = self.live[qid]
            e["status"], e["t0"] = "running", now
            tgt = ev.get("tgt") or 0
            e["cur"], e["tgt"] = float(ev.get("cur", 0) or 0), tgt
            e["pct"] = e["disp"] = (min(100.0, ev.get("cur", 0) / tgt * 100.0) if tgt else 0.0)
            self._cur_qid = qid
            self._render_list(pin_top=True)
            self._update_tabs()
        elif tp == "tick":
            self._proc, self._expected = ev.get("proc", self._proc), ev.get("expected", self._expected)
            e = self.live.get(self._cur_qid) if self._cur_qid else None
            if e and e["status"] == "running" and ev.get("name"):
                e["cur"], e["tgt"] = float(ev.get("cur", 0) or 0), ev.get("tgt") or e.get("tgt") or 0
                e["pct"] = max(e["pct"], min(99.0, float(ev.get("frac", 0.0)) * 100.0))
        elif tp == "end":
            self._proc = ev.get("proc", self._proc)
            qid = self._cur_qid or self._resolve(ev.get("name", ""))
            self._cur_qid = None
            e = self.live.get(qid) if qid else None
            if e is None:
                return
            res = ev.get("result")
            if res == "done":
                e.update(status="finishing", pct=100.0, t_fin=now)
                q = self._find(qid)
                if q:
                    self._gained += quest_orbs(q)
                    q["state"], q["runnable"] = "completed", False
                    q["progress"] = q.get("target") or q.get("progress", 0)
                    q["completed_ms"] = int(time.time() * 1000)
            else:
                e.update(status="failed" if res == "failed" else "skipped", t_end=now)
            self.model.touch_id(qid)
            self._update_tabs()
        self._update_hero()
        self._fx_start()

    def _run_done(self, res, data):
        self._run_active = False
        stopped = bool(isinstance(data, dict) and (data.get("stopped") or data.get("failed_run")))
        n_done = (data or {}).get("done", 0) if isinstance(data, dict) else 0
        for qid in [k for k, e in self.live.items() if e["status"] in ("queued", "running")]:
            del self.live[qid]
        late = getattr(self, "_fetched_late", None)
        self._fetched_late = None
        fresh = res if (res and res.get("ok")) else late
        if fresh:
            self._apply(fresh)
        else:
            self._render_list()
        if isinstance(data, dict) and self._gained > 0:
            data["orbs_gained"] = self._gained
            self.win.toast.show_msg(t("o_gained", n=fmt_orbs(self._gained)), "success", 3200)
        if n_done and not stopped:
            self._hero_mode, self._hero_done_n = "finished", n_done
            self.hero_ring.set_spinning(False)
            self.hero_ring.set_caption("")
            self.hero_ring.set_percent(100.0)
            self.hero_ring.set_check(True)
            QTimer.singleShot(HERO_DONE_MS, self._hero_idle)
        else:
            self._hero_mode = "idle"
            if stopped:
                self.win.toast.show_msg(t("qp_stopped"), "warn")
        self._stopping = False
        self._update_tabs()
        self._update_hero()
        self._update_selbar()
        self._fx_start()
        self.statsChanged.emit()

    def _hero_idle(self):
        if self._hero_mode == "finished":
            self._hero_mode = "idle"
            self.hero_ring.set_check(False)
            self._update_hero()

    def _fx_start(self):
        if not self._fx.isActive():
            self._fx.start()

    def _fx_tick(self):
        now = time.monotonic()
        if self._hero_mode == "running" and int(now) != getattr(self, "_last_sec", -1):
            self._last_sec = int(now)
            self.hero_sub.setText(self._time_line())
        relayout = False
        removed = False
        for qid, e in list(self.live.items()):
            d = e["pct"] - e["disp"]
            if abs(d) > 0.05:
                e["disp"] += d * (0.34 if e["pct"] >= 100.0 else 0.16)
            else:
                e["disp"] = e["pct"]
            if e["pct"] >= 100.0 and e["disp"] >= 99.4 and e["shock"] is None:
                e["shock"] = now
            if e["status"] == "finishing":
                el = now - e["t_fin"]
                if el > FIN_HOLD:
                    k = min(1.0, (el - FIN_HOLD) / FIN_OUT)
                    e["alpha"] = 1.0 - k
                    e["collapse"] = max(0.0, 1.0 - _ease_in(k)) if k < 1.0 else 0.0
                    relayout = True
                    if k >= 1.0:
                        del self.live[qid]
                        self.model.remove_id(qid)
                        removed = True
            elif e["status"] in ("failed", "skipped") and e["t_end"] and now - e["t_end"] > RESULT_HOLD:
                del self.live[qid]
                self.model.touch_id(qid)
        if relayout or removed:
            self.view.doItemsLayout()
        if removed:
            self._update_tabs()
            self._sync_stack()
            self._update_hero()
        if self._hero_mode == "running":
            cur = self.live.get(self._cur_qid) if self._cur_qid else None
            frac = (cur["pct"] / 100.0) if cur and cur["status"] == "running" else 0.0
            if self._expected:
                self.hero_ring.set_percent(min(99.0, (self._proc + frac) / self._expected * 100.0))
        self.view.viewport().update()
        if not self.live and self._hero_mode != "running" and not self._run_active:
            self._fx.stop()

    def _apply(self, res):
        self._loaded = True
        self._all = res["quests"]
        self._fetched_at = res.get("fetched_at") or 0.0
        self._render()

    def _show_message(self, icon, color, text, fetch=False):
        _clear_layout(self.msg_lay)
        self.msg_lay.addStretch()
        self.msg_lay.addWidget(IconBadge(icon, color, 56, 28), 0, Qt.AlignHCenter)
        self.msg_lay.addSpacing(8)
        lb = mk_label(text, "muted", wrap=True)
        lb.setAlignment(Qt.AlignCenter)
        self.msg_lay.addWidget(lb)
        if fetch:
            self.msg_lay.addSpacing(8)
            b = GlowButton(t("qp_refresh"), "gold", icon="refresh", px=15, h=42, pad=24)
            b.clicked.connect(self._fetch)
            self.msg_lay.addWidget(b, 0, Qt.AlignHCenter)
        self.msg_lay.addStretch()
        self.stack.setCurrentIndex(1)

    def _on_tab(self, _b=None):
        self._tab = self.g_tab.checkedButton().property("key")
        self._render_list()

    def _visible(self) -> list[dict]:
        q_ = self.search.text().strip().lower()
        tab = self._tab
        out = []
        for it in self._all:
            if it["group"] not in GROUPS:
                continue
            e = self.live.get(it["id"])
            if not e and not self._pass(it):
                continue
            if tab == "ready":
                if not ((it["runnable"] and it["state"] != "completed") or e):
                    continue
            elif tab == "running":
                if not (e and e["status"] in ("running", "finishing")):
                    continue
            elif tab == "done":
                if it["state"] != "completed" or e:
                    continue
            elif tab == "expired":
                if it["state"] != "expired":
                    continue
            if q_ and q_ not in (it["name"] + " " + it["game"] + " " + it["publisher"]).lower():
                continue
            out.append(it)
        if tab == "done":
            out.sort(key=lambda x: x.get("completed_ms") or 0, reverse=True)
        elif tab == "ready":
            rank = {"running": 0, "finishing": 0, "queued": 2}
            out.sort(key=lambda x: rank.get((self.live.get(x["id"]) or {}).get("status"), 1))
        return out

    def _render(self):
        if not self._loaded:
            return
        self._prune_selected()
        self._update_tabs()
        self._update_hero()
        self._render_list()

    def _render_list(self, pin_top=False):
        if not self._loaded:
            return
        vis = self._visible()
        sb = self.view.verticalScrollBar()
        keep = 0 if pin_top else sb.value()
        self.model.set_items(vis)
        self.view.doItemsLayout()
        sb.setValue(keep)
        QTimer.singleShot(0, lambda: sb.setValue(keep))
        self._sync_stack()
        self._update_selbar()

    def _sync_stack(self):
        if self.model.items:
            self.stack.setCurrentIndex(0)
            return
        if not self._all:
            self._show_message("layers", CYAN, t("lib_empty"), fetch=True)
        elif self.search.text().strip():
            self._show_message("search", YELLOW, t("qp_empty_search"))
        else:
            key = {"ready": "qp_empty_ready", "running": "qp_empty_running",
                   "done": "qp_empty_done", "expired": "qp_empty_expired"}[self._tab]
            ic, col = (("check-circle", GREEN) if self._tab == "ready" else ("layers", CYAN))
            self._show_message(ic, col, t(key))

    def _counts(self) -> dict:
        st = section_stats(self._all, GROUPS)
        ready = self._ready_list()
        running = sum(1 for e in self.live.values() if e["status"] == "running")
        done, expired = st["done"], st["expired"]
        if self._filtered():
            done = sum(1 for q in self._all if q["group"] in GROUPS and q["state"] == "completed"
                       and self._pass(q))
            expired = sum(1 for q in self._all if q["group"] in GROUPS and q["state"] == "expired"
                          and self._pass(q))
        return {"ready": len(ready), "running": running, "done": done,
                "expired": expired, "active": st["active"], "all_done": st["done"],
                "orbs": sum(quest_orbs(q) for q in ready)}

    def _update_tabs(self):
        c = self._counts()
        for key, lab in TABS:
            self.tab_btns[key].setText(f"{t(lab)} {c[key]}")
        self.tab_btns["expired"].setVisible(c["expired"] > 0 or self._tab == "expired")

    def _time_line(self) -> str:
        from ui.quest_list import _mmss
        el = time.monotonic() - getattr(self, "_run_t0", time.monotonic())
        left = 0.0
        for qid, e in self.live.items():
            q = self._find(qid)
            tgt = float(e.get("tgt") or (q.get("target") if q else 0) or 0)
            if e["status"] == "running":
                left += max(0.0, tgt - float(e.get("cur") or 0.0))
            elif e["status"] == "queued":
                left += tgt
        return t("qp_time_line", el=_mmss(el), left=_mmss(left))

    def _update_hero(self):
        c = self._counts()
        mode = self._hero_mode
        orbs = orbs_summary(self._all)["available"] if self._all else 0
        sub = (f"{t('qp_orbs_avail')}: <span style='color:{ACCENT}; font-weight:800;'>"
               f"{fmt_orbs(orbs)}</span> · {t('qp_done_of', a=c['all_done'], b=c['active'])}")
        if mode == "running":
            title = t("qp_run_title", a=min(self._proc + 1, self._expected) if self._proc < self._expected
                      else self._expected, b=self._expected)
            self.hero_ring.set_spinning(True)
            self.hero_ring.set_check(False)
            self.hero_ring.set_caption(f"{self._proc}/{self._expected}")
            sub = self._time_line()
        elif mode == "finished":
            title = t("qp_all_done", n=self._hero_done_n)
            sub = (f"<span style='color:{GREEN};'>{t('qp_all_done_sub')}</span>" +
                   (f" · <span style='color:{ACCENT}; font-weight:800;'>"
                    f"{t('qp_gained', n=fmt_orbs(self._gained))}</span>" if self._gained else ""))
        else:
            title = t("qp_ready_n", n=c["ready"]) if c["ready"] else t("qp_no_ready")
            self.hero_ring.set_spinning(False)
            self.hero_ring.set_caption(t("qp_tab_done"))
            self.hero_ring.set_percent(float(round(c["all_done"] / c["active"] * 100)) if c["active"] else 0.0)
        self.hero_title.setText(title)
        self.hero_sub.setText(sub)
        sel = set(self.selected) & {q["id"] for q in self._ready_list()}
        if mode == "idle" and c["ready"]:
            if sel:
                self.hero_pick.setText(t("qp_pick_sel", n=len(sel), o=fmt_orbs(self._orbs_of(sel))))
            else:
                self.hero_pick.setText(t("qp_pick_all", n=c["ready"], o=fmt_orbs(c["orbs"])))
        else:
            self.hero_pick.setText("")

        stop = self._run_active
        self.b_run_all.set_kind("stop" if stop else "gold")
        self.b_run_all.set_icon("stop" if stop else "bolt")
        if stop:
            self.b_run_all.setText(t("stopping") if self._stopping else t("qp_stop_all"))
            self.b_run_all.setEnabled(not self._stopping)
        else:
            self.b_run_all.setText(t("qp_run_sel", n=len(sel)) if sel else t("qp_run_all", n=c["ready"]))
            self.b_run_all.setEnabled(c["ready"] > 0 and self._loaded)
        self.b_fetch.setEnabled(not stop)
        self.b_orbs.setEnabled(not stop)
        self.b_filter.setEnabled(not stop)
