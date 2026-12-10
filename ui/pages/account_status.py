"""Account status page: standing, violations, Orbs, quest limits, rate limit, security."""
import asyncio
from datetime import datetime

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from core.account_status import STANDING, account_status
from core.orbs import fmt_orbs
from core.rate_limit_guard import guard
from core.safety import ORBS_WARN_THRESHOLD, fmt_wait, is_hoarding, safety
from ui.effects import cascade
from ui.i18n import t
from ui.services import _proxy_for
from ui.theme import CYAN, GOLD, PINK, mk_btn, mk_label
from ui.widgets import Chip, GlowBar, mk_panel, page_header, section_title

TONES = {"good": "ok", "limited": "warn", "very_limited": "warn", "at_risk": "err", "suspended": "err"}
BUCKETS = {"quests:enroll": "as_b_enroll", "quests:heartbeat": "as_b_heartbeat",
           "quests:video-progress": "as_b_video", "quests:me": "as_b_me"}


def _panel(icon, title):
    p = mk_panel()
    lay = QVBoxLayout(p)
    lay.setContentsMargins(22, 16, 22, 18)
    lay.setSpacing(10)
    lay.addWidget(section_title(icon, title))
    return p, lay


def _row(lay, label):
    row = QHBoxLayout()
    row.addWidget(mk_label(label, "muted"))
    row.addStretch()
    chip = Chip("—", "info")
    row.addWidget(chip)
    lay.addLayout(row)
    return chip


class AccountStatusPage(QWidget):
    def __init__(self, account, win):
        super().__init__()
        self.account, self.win = account, win
        self.busy = False
        self.loaded = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(2, 2, 2, 2)
        outer.setSpacing(14)
        self.checked = Chip(t("as_never"), "info", "clock")
        self.btn = mk_btn(t("as_refresh"), "ghost", self.refresh, icon="refresh")
        self.header = page_header(t("nav_status"), t("as_sub"), [self.checked, self.btn])
        outer.addWidget(self.header)

        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sc.viewport().setAutoFillBackground(False)
        host = QWidget()
        host.setAutoFillBackground(False)
        body = QVBoxLayout(host)
        body.setContentsMargins(0, 0, 6, 0)
        body.setSpacing(14)
        sc.setWidget(host)
        outer.addWidget(sc, 1)

        # standing: the five levels in order, the current one lit
        p1, lay = _panel("shield", t("as_standing"))
        scale = QHBoxLayout()
        scale.setSpacing(6)
        self.steps = {}
        for key in STANDING.values():
            self.steps[key] = Chip(t("as_st_" + key), "")
            scale.addWidget(self.steps[key], 1)
        lay.addLayout(scale)
        self.standing = _row(lay, t("as_standing"))
        lay.addWidget(mk_label(t("as_viol"), "metricLabel"))
        self.viol_box = QVBoxLayout()
        lay.addLayout(self.viol_box)
        body.addWidget(p1)

        p2, lay = _panel("star", t("as_balance"))
        self.balance = _row(lay, t("as_balance"))
        self.bal_bar = GlowBar(10, GOLD, PINK)
        lay.addWidget(self.bal_bar)
        lay.addWidget(mk_label(t("as_orbs_hint", n=fmt_orbs(ORBS_WARN_THRESHOLD)), "muted", wrap=True))
        body.addWidget(p2)

        p3, lay = _panel("target", t("as_quests"))
        self.quests = _row(lay, t("as_quests"))
        self.pace = _row(lay, t("as_pace"))
        body.addWidget(p3)

        p4, lay = _panel("clock", t("as_rate"))
        self.rate = {b: _row(lay, t(k)) for b, k in BUCKETS.items()}
        self.rate["other"] = _row(lay, t("as_b_other"))
        lay.addWidget(mk_label(t("as_note"), "muted", wrap=True))
        body.addWidget(p4)

        p5, lay = _panel("user", t("as_sec"))
        self.sec = {k: _row(lay, t("as_" + k)) for k in ("email", "mfa", "phone")}
        body.addWidget(p5)
        body.addStretch()
        self.panels = [p1, p2, p3, p4, p5]

        # rate limit and pacing are local, so they can tick live
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)

    def showEvent(self, e):
        super().showEvent(e)
        self._tick()
        self.timer.start(1000)
        if not self.loaded:
            self.loaded = True
            QTimer.singleShot(200, self, self.refresh)

    def hideEvent(self, e):
        self.timer.stop()
        super().hideEvent(e)

    def play_in(self):
        cascade([self.header] + self.panels, 0, 70)

    def _tick(self):
        token = self.account["token"]
        waits = guard.active_waits(token)
        other = [s for b, s in waits.items() if b not in BUCKETS]
        if other:
            waits["other"] = max(other)
        for bucket, chip in self.rate.items():
            s = waits.get(bucket, 0)
            chip.set(*((t("as_wait", time=fmt_wait(s)), "warn") if s else (t("as_none"), "ok")))
        if not safety.enforced:
            self.pace.set(t("as_pace_off"), "warn")
        else:
            s = safety.wait_needed(token)
            self.pace.set(*((t("as_wait", time=fmt_wait(s)), "info") if s else (t("as_pace_ready"), "ok")))

    def refresh(self):
        if self.busy:
            return
        self.busy = True
        self.btn.setEnabled(False)
        self.checked.set(t("stats_loading"), "info")
        token, uid = self.account["token"], self.account["user_id"]

        async def job():
            return await asyncio.to_thread(account_status, token, _proxy_for(uid))

        self.win.bridge.submit(job(), self._got)

    def _violations(self, items):
        while self.viol_box.count():
            self.viol_box.takeAt(0).widget().deleteLater()
        if not items:
            text = t("as_unknown") if items is None else t("as_viol_none")
            self.viol_box.addWidget(mk_label(text, "muted"))
            return
        for v in items:
            line = v["text"] or t("as_viol_item")
            if v["until"]:
                line += "\n" + t("as_until", d=v["until"])
            lb = mk_label(line, None, wrap=True)
            lb.setTextFormat(Qt.PlainText)
            self.viol_box.addWidget(lb)

    def _got(self, res, exc):
        self.busy = False
        self.btn.setEnabled(True)
        ok = not exc and bool(res) and not res["token_invalid"]
        if not ok:
            res = {}
        unknown = (t("as_unknown"), "info")
        if not exc and not ok:
            self.checked.set(t("stats_token_invalid"), "err")
        elif exc:
            self.checked.set(t("stats_fail"), "err")
        else:
            self.checked.set(t("as_checked", time=datetime.now().strftime("%H:%M")), "ok")

        st = res.get("standing")
        for key, chip in self.steps.items():
            chip.set(tone=TONES[key] if key == st else "")
        self.standing.set(*((t("as_st_" + st), TONES[st]) if st else unknown))
        self._violations(res.get("violations"))

        bal = res.get("balance")
        self.balance.set(*(unknown if bal is None else
                           (f"{fmt_orbs(bal)} Orbs", "warn" if is_hoarding(bal) else "ok")))
        self.bal_bar.set_fraction(min(1.0, (bal or 0) / ORBS_WARN_THRESHOLD), 900)

        b = res.get("blocked")
        self.quests.set(*(unknown if b is None else
                          ((t("as_blocked", d=b), "err") if b else (t("as_open"), "ok"))))
        sec = res.get("security")
        for key, chip in self.sec.items():
            chip.set(*(unknown if sec is None else
                       ((t("as_yes"), "ok") if sec[key] else (t("as_no"), "warn"))))
