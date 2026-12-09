from __future__ import annotations

import re
import time

_ORB_RE = re.compile(r"(\d[\d,\.]*)\s*orbs?\b", re.I)
RISK_HOURS = 48


def orbs_from_text(s) -> int:
    if not s:
        return 0
    total = 0
    for m in _ORB_RE.finditer(str(s)):
        digits = re.sub(r"[^\d]", "", m.group(1))
        if digits:
            total += int(digits)
    return total


def orbs_from_cfg(cfg: dict) -> int:
    total = 0
    try:
        for r in (cfg.get("rewards_config") or {}).get("rewards") or []:
            oq = r.get("orb_quantity")
            if isinstance(oq, (int, float)) and oq > 0:
                total += int(oq)
                continue
            m = r.get("messages") or {}
            total += orbs_from_text(m.get("name") or m.get("name_with_article"))
    except Exception:
        return 0
    return total


def quest_orbs(q: dict) -> int:
    v = q.get("orbs")
    if isinstance(v, int) and v > 0:
        return v
    return orbs_from_text(q.get("reward"))


_ORB_ONLY_RE = re.compile(r"^\s*\d[\d,\.]*\s*orbs?\s*$", re.I)


def is_orbs_only(q: dict) -> bool:
    if quest_orbs(q) <= 0:
        return False
    parts = [p for p in re.split(r"\s*\+\s*", str(q.get("reward") or "")) if p.strip()]
    return all(_ORB_ONLY_RE.match(p) for p in parts)


def fmt_orbs(n: int) -> str:
    return f"{int(n):,}"


def orbs_summary(quests, history=(), missed=(), groups=None, selected=None,
                 now_ms: int | None = None) -> dict:
    now_ms = now_ms or int(time.time() * 1000)
    risk_ms = now_ms + RISK_HOURS * 3600 * 1000

    def ok(g):
        return groups is None or g in groups

    earned, earned_n, seen = 0, 0, set()
    for q in quests:
        if q.get("state") == "completed" and ok(q.get("group")):
            seen.add(str(q.get("id")))
            o = quest_orbs(q)
            if o:
                earned += o
                earned_n += 1
    for h in history or ():
        if str(h.get("id")) in seen or not ok(h.get("group")):
            continue
        seen.add(str(h.get("id")))
        o = quest_orbs(h)
        if o:
            earned += o
            earned_n += 1

    avail = avail_n = risk = risk_n = unsup = unsup_n = 0
    lost, lost_n, lost_ids = 0, 0, set()
    sel_o = sel_n = 0
    for q in quests:
        if not ok(q.get("group")):
            continue
        st, o = q.get("state"), quest_orbs(q)
        qid = str(q.get("id"))
        if selected and qid in selected and q.get("runnable"):
            sel_o += o
            sel_n += 1
        if not o:
            continue
        if st == "expired":
            lost += o
            lost_n += 1
            lost_ids.add(qid)
        elif st in ("available", "enrolled"):
            if q.get("runnable"):
                avail += o
                avail_n += 1
                exp = q.get("expires_ms")
                if exp and now_ms < exp <= risk_ms:
                    risk += o
                    risk_n += 1
            else:
                unsup += o
                unsup_n += 1
    for m in missed or ():
        if str(m.get("id")) in lost_ids or str(m.get("id")) in seen or not ok(m.get("group")):
            continue
        o = quest_orbs(m)
        if o:
            lost += o
            lost_n += 1
            lost_ids.add(str(m.get("id")))

    total_possible = earned + avail + lost
    return {
        "earned": earned, "earned_n": earned_n,
        "available": avail, "available_n": avail_n,
        "risk": risk, "risk_n": risk_n,
        "lost": lost, "lost_n": lost_n,
        "unsupported": unsup, "unsupported_n": unsup_n,
        "selected": sel_o, "selected_n": sel_n,
        "after_selected": earned + sel_o,
        "potential": earned + avail,
        "pct": (earned / total_possible) if total_possible else 0.0,
    }
