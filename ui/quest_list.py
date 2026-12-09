import math
import time
from PySide6.QtCore import (QAbstractListModel, QModelIndex, QPointF, QRectF, QSize, Qt, Signal)
from PySide6.QtGui import (QColor, QFont, QFontMetrics, QLinearGradient, QPainter, QPainterPath,
                           QPen)
from PySide6.QtWidgets import (QListView, QStyle, QStyledItemDelegate)
from core.orbs import fmt_orbs, quest_orbs
from ui import icons
from ui.i18n import t
from ui.glowbtn import CYCLE, paint_glow_button
from ui.loader import draw_ring
from ui.theme import CYAN, GOLD, TONE_COL, VIOLET

_GROUP_STYLE = {
    "video": ("video", CYAN, "f_video"),
    "play": ("gamepad", VIOLET, "f_play"),
    "achievement": ("trophy", GOLD, "f_ach"),
    "other": ("info", "#8C99B0", ""),
}
_STATE_CHIP = {
    "available": ("st_available", "cyan", "clock"),
    "enrolled": ("st_enrolled", "gold", "activity"),
    "completed": ("st_completed", "ok", "check-circle"),
    "expired": ("st_expired", "err", "x-circle"),
}

ROLE = int(Qt.UserRole) + 1

ACCENT = "#F6B73C"
TEAL = "#5CC8EE"
OK = "#3EDC9A"
BAD = "#FF6B7A"
WARN = "#FFD93D"
MUTED = "#8E99B8"

CARD_H = 120
GAP = 12
BTN_W, BTN_H = 116, 40
CHK = 24
TIME_W = 128
RING = 78
PAD = 22
TRAIL = 20

FIN_HOLD = 1.6
FIN_OUT = 0.38


def _mmss(sec) -> str:
    s = int(max(0, sec))
    return f"{s // 3600:d}:{(s % 3600) // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60:02d}:{s % 60:02d}"


def _fmt_target(sec: int) -> str:
    if sec >= 60:
        return t("min_n", n=max(1, round(sec / 60)))
    return t("sec_n", n=int(sec))


def _fmt_left(ms):
    if not ms:
        return None
    left = (ms - time.time() * 1000) / 3_600_000.0
    if left <= 0:
        return None
    if left < 1:
        return t("left_soon"), "err"
    if left < 24:
        return t("left_hours", n=int(left)), "warn"
    return t("left_days", n=int(left // 24)), ""


def _age_text(ts):
    if not ts:
        return ""
    sec = max(0, time.time() - ts)
    if sec < 60:
        return t("lib_age_now")
    if sec < 3600:
        return t("lib_age_min", n=int(sec // 60))
    return t("lib_age_hr", n=int(sec // 3600))


def _has_arabic(s: str) -> bool:
    return any("؀" <= ch <= "ۿ" for ch in s)


class QuestModel(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.items: list[dict] = []

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def data(self, index, role=Qt.DisplayRole):
        if index.isValid() and role == ROLE:
            return self.items[index.row()]
        return None

    def set_items(self, items):
        self.beginResetModel()
        self.items = items
        self.endResetModel()

    def row_of(self, qid):
        for i, it in enumerate(self.items):
            if it["id"] == qid:
                return i
        return -1

    def remove_id(self, qid) -> bool:
        i = self.row_of(qid)
        if i < 0:
            return False
        self.beginRemoveRows(QModelIndex(), i, i)
        del self.items[i]
        self.endRemoveRows()
        return True

    def touch_id(self, qid):
        i = self.row_of(qid)
        if i >= 0:
            self.dataChanged.emit(self.index(i), self.index(i))

    def touch_all(self):
        if self.items:
            self.dataChanged.emit(self.index(0), self.index(len(self.items) - 1))


class QuestDelegate(QStyledItemDelegate):

    def __init__(self, live: dict, parent=None):
        super().__init__(parent)
        self.live = live
        self.busy = lambda: False
        self.hover_btn = None
        self.rtl_now = False
        self.press_btn = None
        self.selected: set = set()
        self.show_checks = lambda: False

    def sizeHint(self, option, index):
        q = index.data(ROLE)
        e = self.live.get(q["id"]) if q else None
        k = e["collapse"] if e else 1.0
        return QSize(option.rect.width(), max(1, int(round(CARD_H * k))))

    @staticmethod
    def card_rect(row_rect) -> QRectF:
        return QRectF(row_rect).adjusted(1, GAP / 2, -1, -GAP / 2)

    @staticmethod
    def _lead(rect, off, w, rtl):
        return rect.right() - off - w if rtl else rect.left() + off

    @staticmethod
    def _trail(rect, off, w, rtl):
        return rect.left() + off if rtl else rect.right() - off - w

    def btn_rect(self, card, rtl) -> QRectF:
        x = self._trail(card, TRAIL, BTN_W, rtl)
        return QRectF(x, card.center().y() - BTN_H / 2, BTN_W, BTN_H)

    def ring_rect(self, card, rtl) -> QRectF:
        x = self._trail(card, TRAIL + BTN_W + 12, RING, rtl)
        return QRectF(x, card.center().y() - RING / 2, RING, RING)

    def time_rect(self, card, rtl) -> QRectF:
        rr = self.ring_rect(card, rtl)
        x = rr.right() + 12 if rtl else rr.left() - 12 - TIME_W
        return QRectF(x, card.center().y() - 32, TIME_W, 64)

    def _time_block(self, p, r, entry, q, rtl=False):
        tgt = float(entry.get("tgt") or q.get("target") or 0)
        cur = float(entry.get("cur") or 0.0)
        if tgt:
            cur = min(cur, tgt)
        left = max(0.0, tgt - cur)
        p.save()
        path = QPainterPath()
        path.addRoundedRect(r, 14, 14)
        p.fillPath(path, QColor(255, 255, 255, 12))
        p.setPen(QPen(QColor(255, 255, 255, 34), 1))
        p.drawPath(path)
        half = r.height() / 2
        pad = 12
        fl, fv = self._font(12, QFont.DemiBold), self._font(16, QFont.Bold)
        rows = ((t("qp_el"), _mmss(cur), "#FFFFFF", "#8F98BA"),
                (t("qp_left"), _mmss(left), OK, OK))
        for i, (lab, val, vcol, dot) in enumerate(rows):
            row = QRectF(r.left() + pad, r.top() + i * half, r.width() - 2 * pad, half)
            d = 6.0
            dx = row.right() - d if rtl else row.left()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(dot))
            p.drawEllipse(QRectF(dx, row.center().y() - d / 2, d, d))
            lw = row.width() * 0.45
            lx = row.right() - d - 7 - lw if rtl else row.left() + d + 7
            p.setFont(fl)
            p.setPen(QColor("#9AA4C6"))
            p.drawText(QRectF(lx, row.top(), lw, row.height()),
                       (Qt.AlignRight if rtl else Qt.AlignLeft) | Qt.AlignVCenter, lab)
            p.setFont(fv)
            p.setPen(QColor(vcol))
            vw = row.width() - d - 7 - lw
            vx = row.left() if rtl else row.right() - vw
            p.drawText(QRectF(vx, row.top(), vw, row.height()),
                       (Qt.AlignLeft if rtl else Qt.AlignRight) | Qt.AlignVCenter | Qt.TextForceLeftToRight, val)
        p.setPen(QPen(QColor(255, 255, 255, 26), 1))
        p.drawLine(QPointF(r.left() + pad, r.center().y()), QPointF(r.right() - pad, r.center().y()))
        p.restore()

    def can_select(self, q) -> bool:
        return bool(self.show_checks() and q and q.get("runnable") and q["state"] != "completed"
                    and q["id"] not in self.live)

    def check_rect(self, card, rtl) -> QRectF:
        x = self._lead(card, PAD - 4, CHK, rtl)
        return QRectF(x, card.center().y() - CHK / 2, CHK, CHK)

    def _checkbox(self, p, rect, on):
        p.save()
        r = rect.adjusted(1, 1, -1, -1)
        if on:
            p.setBrush(QColor(246, 183, 60))
            p.setPen(QPen(QColor(255, 215, 130), 1.2))
        else:
            p.setBrush(QColor(255, 255, 255, 14))
            p.setPen(QPen(QColor(255, 255, 255, 90), 1.6))
        p.drawRoundedRect(r, 8, 8)
        if on:
            ic = int(CHK - 8)
            p.drawPixmap(int(rect.left() + 4), int(rect.top() + 4), icons.pixmap("check", "#1B1300", ic, 2.0, 2.6))
        p.restore()

    def action_at(self, q, entry):
        """(action, enabled, label): action = run | stop | None."""
        st = entry["status"] if entry else None
        if q["state"] == "completed" or q["state"] == "expired":
            return None, False, ""
        if st == "running":
            return "stop", True, t("qp_stop")
        if st == "finishing":
            return None, False, ""
        if q["runnable"]:
            return "run", not self.busy(), t("qp_run")
        return None, False, ""

    @staticmethod
    def _font(px, weight=QFont.Normal):
        f = QFont()
        f.setPixelSize(px)
        f.setWeight(weight)
        return f

    @staticmethod
    def _col(c, a=255):
        q = QColor(c)
        q.setAlpha(a)
        return q

    def _text(self, p, rect, text, font, color, rtl, flags=0):
        p.setFont(font)
        p.setPen(QColor(color))
        fl = Qt.AlignVCenter | Qt.AlignAbsolute | (Qt.AlignRight if rtl else Qt.AlignLeft) | flags
        if text and not _has_arabic(text):
            fl |= Qt.TextForceLeftToRight
        p.drawText(rect, fl, text)

    def _pill(self, p, x_off, y, text, color, rtl, rect):
        f = self._font(13, QFont.DemiBold)
        w = QFontMetrics(f).horizontalAdvance(text) + 26
        h = 28
        box = QRectF(self._lead(rect, x_off, w, rtl), y, w, h)
        path = QPainterPath()
        path.addRoundedRect(box, 14, 14)
        p.fillPath(path, self._col(color, 36))
        p.setPen(QPen(self._col(color, 70), 1))
        p.drawPath(path)
        p.setFont(f)
        p.setPen(self._col(color))
        p.drawText(box, Qt.AlignCenter, text)
        return w

    def _button(self, p, rect, label, kind, enabled, hover, now=0.0, qid=""):
        phase = (sum(map(ord, str(qid))) % 97) / 97.0 * CYCLE
        paint_glow_button(p, rect, "gold" if kind == "run" else "stop", label, enabled=enabled,
                          hover=1.0 if hover else 0.0, press=1.0 if (hover and self.press_btn == qid) else 0.0,
                          t=now, phase=phase,
                          icon="play" if kind == "run" else "stop", px=15,
                          rtl=self.rtl_now)

    def _badge(self, p, rect, label, color, icon):
        path = QPainterPath()
        path.addRoundedRect(rect, 16, 16)
        p.fillPath(path, self._col(color, 30))
        p.setPen(QPen(self._col(color, 90), 1))
        p.drawPath(path)
        f = self._font(16, QFont.Bold)
        fm = QFontMetrics(f)
        ic = 20
        tw = fm.horizontalAdvance(label)
        total = ic + 7 + tw
        x0 = rect.center().x() - total / 2
        p.drawPixmap(int(x0), int(rect.center().y() - ic / 2), icons.pixmap(icon, color, ic, 2.0))
        p.setFont(f)
        p.setPen(QColor(color))
        p.drawText(QRectF(x0 + ic + 7, rect.top(), tw + 4, rect.height()),
                   Qt.AlignVCenter | Qt.AlignAbsolute | Qt.AlignLeft, label)

    def paint(self, p, option, index):
        q = index.data(ROLE)
        if not q:
            return
        widget = option.widget
        dpr = widget.devicePixelRatioF() if widget is not None else 2.0
        rtl = option.direction == Qt.RightToLeft
        now = time.monotonic()
        entry = self.live.get(q["id"])
        st = entry["status"] if entry else None
        done = q["state"] == "completed"

        p.save()
        p.setClipRect(option.rect)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)

        full = QRectF(option.rect.left(), option.rect.center().y() - CARD_H / 2,
                      option.rect.width(), CARD_H)
        rect = self.card_rect(full)
        if entry:
            p.setOpacity(max(0.0, min(1.0, entry["alpha"])))

        accent = None
        if st in ("running", "finishing"):
            accent = OK
        elif st == "failed":
            accent = BAD
        elif st == "skipped":
            accent = WARN

        path = QPainterPath()
        path.addRoundedRect(rect, 16, 16)
        g = QLinearGradient(rect.left(), rect.top(), rect.right(), rect.bottom())
        g.setColorAt(0.0, QColor(255, 255, 255, 22))
        g.setColorAt(1.0, QColor(255, 255, 255, 9))
        p.fillPath(path, g)
        if accent:
            p.fillPath(path, self._col(accent, 14))
        can_sel = self.can_select(q)
        picked = can_sel and q["id"] in self.selected
        if picked:
            p.fillPath(path, self._col(ACCENT, 22))
        hover = bool(option.state & QStyle.State_MouseOver) and q["runnable"] and not done      # State_MouseOver
        if accent:
            pulse = 0.5 + 0.5 * math.sin(now * 3.0)
            a = 90 + int(70 * pulse) if st == "running" else 190
            p.setPen(QPen(self._col(accent, a), 1.6))
        elif picked:
            p.setPen(QPen(self._col(ACCENT, 190), 1.6))
        elif hover:
            p.setPen(QPen(self._col(ACCENT, 110), 1.2))
        else:
            p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        p.drawPath(path)

        if st == "finishing":
            el = now - (entry["t_fin"] or now)
            if el < 0.7:
                flash = QPainterPath()
                flash.addRoundedRect(rect, 16, 16)
                p.fillPath(flash, self._col(OK, int(80 * (1 - el / 0.7) ** 1.6)))

        brect = self.btn_rect(rect, rtl)
        action, enabled, label = self.action_at(q, entry)
        if action:
            self.rtl_now = rtl
            self._button(p, brect, label, action, enabled,
                         self.hover_btn == q["id"] and enabled, now, q["id"])
        elif done or st == "finishing":
            self._badge(p, brect, t("qp_done_badge"), OK, "check-circle")
        elif q["state"] == "expired":
            self._badge(p, brect, t("qp_expired_badge"), BAD, "x-circle")

        show_ring = st in ("running", "finishing", "queued")
        if show_ring and st != "queued":
            rr = self.ring_rect(rect, rtl)
            shock = None
            check = 0.0
            if entry["shock"] is not None:
                shock = (now - entry["shock"]) / 0.85
            if st == "finishing" and entry["t_fin"]:
                check = min(1.0, max(0.0, (now - entry["t_fin"] - 0.25) / 0.55))
            draw_ring(p, QPointF(rr.center()), RING, t=now - entry["t0"], disp=entry["disp"],
                      has_pct=True, spin=(st == "running"), shock=shock, check=check,
                      tint=OK if st != "running" else None, dpr=dpr)
            if st == "running":
                self._time_block(p, self.time_rect(rect, rtl), entry, q, rtl)

        right_pad = TRAIL + BTN_W + (12 + RING if show_ring and st != "queued" else 0) + \
            (12 + TIME_W if st == "running" else 0) + 22
        lead = PAD
        if can_sel:
            self._checkbox(p, self.check_rect(rect, rtl), picked)
            lead = PAD + CHK + 14
        tw = max(90.0, rect.width() - lead - right_pad)
        tx = self._lead(rect, lead, tw, rtl)

        name = q["name"]
        sub = q["game"] if q.get("game") and q["game"] != name else (q.get("publisher") or "")

        chips = []
        o = quest_orbs(q)
        if o:
            chips.append((f"Orbs {fmt_orbs(o)}", ACCENT))
        gs = _GROUP_STYLE.get(q.get("group"))
        if gs and gs[2]:
            chips.append((t(gs[2]), gs[1]))
        if q.get("target"):
            chips.append((_fmt_target(q["target"]), TEAL))
        if q["state"] in ("available", "enrolled"):
            lf = _fmt_left(q.get("expires_ms"))
            if lf and lf[1]:
                chips.append((lf[0], TONE_COL.get(lf[1], MUTED)))

        status_txt, status_col = "", None
        if st == "running":
            status_txt, status_col = t("qp_running_now"), OK
        elif st == "queued":
            status_txt, status_col = t("qp_wait"), MUTED
        elif st == "finishing":
            status_txt, status_col = t("qp_finishing"), OK
        elif st == "failed":
            status_txt, status_col = t("qp_failed"), BAD
        elif st == "skipped":
            status_txt, status_col = t("qp_skipped"), WARN
        elif q["group"] == "other":
            status_txt, status_col = t("lib_unsupported"), MUTED

        h_title, h_sub, h_chip, h_stat = 24, 20, 28, 20
        block = h_title + (h_sub if sub else 0) + 6 + (h_chip if chips else 0) + \
            (6 + h_stat if status_txt else 0)
        y = rect.center().y() - block / 2

        f_name = self._font(16, QFont.Bold)
        self._text(p, QRectF(tx, y, tw, h_title),
                   QFontMetrics(f_name).elidedText(name, Qt.ElideRight, int(tw)),
                   f_name, "#FFFFFF", rtl)
        y += h_title
        if sub:
            f_sub = self._font(13)
            self._text(p, QRectF(tx, y, tw, h_sub),
                       QFontMetrics(f_sub).elidedText(sub, Qt.ElideRight, int(tw)),
                       f_sub, "#A3ACCB", rtl)
            y += h_sub
        y += 6
        if chips:
            cx = 0
            for text, col in chips:
                need = QFontMetrics(self._font(13, QFont.DemiBold)).horizontalAdvance(text) + 26
                if cx + need > tw:
                    break
                cx += self._pill(p, lead + cx, y, text, col, rtl, rect) + 8
            y += h_chip
        if status_txt:
            y += 6
            f_st = self._font(13, QFont.DemiBold)
            self._text(p, QRectF(tx, y, tw, h_stat), status_txt, f_st, status_col, rtl)
        p.restore()


class QuestView(QListView):
    actionRequested = Signal(str, str)           # (action, quest id)

    def __init__(self):
        super().__init__()
        self._press = None
        self._tpress = None

    def _sel_q(self, pos):
        idx = self.indexAt(pos)
        d = self.itemDelegate()
        if not idx.isValid() or not isinstance(d, QuestDelegate):
            return None
        q = idx.data(ROLE)
        if not q or not d.can_select(q):
            return None
        rect = self.visualRect(idx)
        full = QRectF(rect.left(), rect.center().y() - CARD_H / 2, rect.width(), CARD_H)
        card = d.card_rect(full)
        rtl = self.layoutDirection() == Qt.RightToLeft
        if not card.contains(QPointF(pos)) or d.btn_rect(card, rtl).contains(QPointF(pos)):
            return None
        return q

    def _hit(self, pos):
        idx = self.indexAt(pos)
        d = self.itemDelegate()
        if not idx.isValid() or not isinstance(d, QuestDelegate):
            return None
        q = idx.data(ROLE)
        if not q:
            return None
        rect = self.visualRect(idx)
        full = QRectF(rect.left(), rect.center().y() - CARD_H / 2, rect.width(), CARD_H)
        card = d.card_rect(full)
        rtl = self.layoutDirection() == Qt.RightToLeft
        action, enabled, _lb = d.action_at(q, d.live.get(q["id"]))
        if action and d.btn_rect(card, rtl).contains(QPointF(pos)):
            return q, action, enabled
        return None

    def mouseMoveEvent(self, e):
        hit = self._hit(e.position().toPoint())
        d = self.itemDelegate()
        hid = hit[0]["id"] if hit else None
        if isinstance(d, QuestDelegate) and d.hover_btn != hid:
            d.hover_btn = hid
            self.viewport().update()
        pick = None if hit else self._sel_q(e.position().toPoint())
        self.viewport().setCursor(Qt.PointingHandCursor if (hit and hit[2]) or pick else Qt.ArrowCursor)
        super().mouseMoveEvent(e)

    def leaveEvent(self, e):
        d = self.itemDelegate()
        if isinstance(d, QuestDelegate) and d.hover_btn is not None:
            d.hover_btn = None
            self.viewport().update()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        hit = self._hit(e.position().toPoint())
        self._press = (hit[0]["id"], hit[1]) if hit and hit[2] else None
        d = self.itemDelegate()
        if isinstance(d, QuestDelegate):
            d.press_btn = self._press[0] if self._press else None
            self.viewport().update()
        pick = None if hit else self._sel_q(e.position().toPoint())
        self._tpress = pick["id"] if pick else None
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        hit = self._hit(e.position().toPoint())
        press, self._press = self._press, None
        d = self.itemDelegate()
        if isinstance(d, QuestDelegate) and d.press_btn is not None:
            d.press_btn = None
            self.viewport().update()
        tpress, self._tpress = self._tpress, None
        super().mouseReleaseEvent(e)
        if tpress:
            pick = self._sel_q(e.position().toPoint())
            if pick and pick["id"] == tpress:
                self.actionRequested.emit("toggle", tpress)
            return
        if press and hit and hit[2] and (hit[0]["id"], hit[1]) == press:
            self.actionRequested.emit(press[1], press[0])
