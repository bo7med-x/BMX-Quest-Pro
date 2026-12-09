from datetime import datetime, timezone

from core.friendly import code_key
from core.orbs import orbs_from_cfg
from core.quest_worker import DISCORD_API, _api

_GROUPS = {
    "WATCH_VIDEO": "video",
    "WATCH_VIDEO_ON_MOBILE": "video",
    "PLAY_ON_DESKTOP": "play",
    "ACHIEVEMENT_IN_ACTIVITY": "achievement",
}
_PRIORITY = ("WATCH_VIDEO", "WATCH_VIDEO_ON_MOBILE", "PLAY_ON_DESKTOP", "ACHIEVEMENT_IN_ACTIVITY")
_UNSUPPORTED = {"STREAM_ON_DESKTOP", "PLAY_ON_XBOX", "PLAY_ON_PLAYSTATION", "PLAY_ACTIVITY"}


def _ms(iso: str | None):
    if not iso:
        return None
    try:
        return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)
    except Exception:
        return None


def _reward(cfg: dict) -> str:
    try:
        rewards = (cfg.get("rewards_config") or {}).get("rewards") or []
        names = []
        for r in rewards:
            m = r.get("messages") or {}
            n = m.get("name") or m.get("name_with_article")
            if n:
                names.append(str(n))
        return " + ".join(names)
    except Exception:
        return ""


def parse_quest(q: dict, now_ms: int) -> dict | None:
    try:
        cfg = q.get("config") or {}
        tasks = (cfg.get("task_config_v2") or {}).get("tasks") or {}
        msgs = cfg.get("messages") or {}
        status = q.get("user_status") or {}
        qid = q["id"]
    except Exception:
        return None

    ttype = next((k for k in _PRIORITY if k in tasks), None)
    group = _GROUPS.get(ttype)
    if not group:
        other = next((k for k in tasks if k in _UNSUPPORTED), None)
        ttype, group = other or (next(iter(tasks), "") if tasks else ""), "other"

    target = 0
    progress = 0
    if ttype and isinstance(tasks.get(ttype), dict):
        target = int(tasks[ttype].get("target") or 0)
    prog = status.get("progress")
    if isinstance(prog, dict) and ttype and isinstance(prog.get(ttype), dict):
        progress = int(prog[ttype].get("value") or 0)

    completed = bool(status.get("completed_at"))
    exp_ms = _ms(cfg.get("expires_at"))
    expired = bool(exp_ms and exp_ms <= now_ms)
    if completed:
        state = "completed"
    elif expired:
        state = "expired"
    elif status.get("enrolled_at"):
        state = "enrolled"
    else:
        state = "available"

    app = cfg.get("application") or {}
    name = msgs.get("quest_name") or app.get("name") or "—"
    return {
        "id": str(qid),
        "name": str(name),
        "game": str(msgs.get("game_title") or app.get("name") or ""),
        "publisher": str(msgs.get("game_publisher") or ""),
        "type": ttype or "",
        "group": group,
        "target": target,
        "progress": min(progress, target) if target else progress,
        "state": state,
        "reward": _reward(cfg),
        "orbs": orbs_from_cfg(cfg),
        "expires_ms": exp_ms,
        "starts_ms": _ms(cfg.get("starts_at")),
        "enrolled_ms": _ms(status.get("enrolled_at")),
        "completed_ms": _ms(status.get("completed_at")),
        "runnable": group != "other" and state in ("available", "enrolled"),
    }


def list_quests(token: str, proxy: str | None = None) -> dict:
    resp = _api("GET", f"{DISCORD_API}/quests/@me", token, proxy=proxy)
    if resp.status_code != 200:
        return {"ok": False, "key": code_key(resp.status_code)}
    try:
        raw = resp.json().get("quests", [])
    except Exception:
        return {"ok": False, "key": "err_unknown"}
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    out = [x for x in (parse_quest(q, now_ms) for q in raw) if x]
    order = {"enrolled": 0, "available": 1, "completed": 2, "expired": 3}
    out.sort(key=lambda x: (order.get(x["state"], 9), x["group"], x["name"].lower()))
    return {"ok": True, "quests": out}


def refresh_states(quests: list, now_ms: int | None = None) -> list:
    if now_ms is None:
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    out = []
    for q in quests:
        q = dict(q)
        exp = q.get("expires_ms")
        if q.get("state") in ("available", "enrolled") and exp and exp <= now_ms:
            q["state"] = "expired"
            q["runnable"] = False
        out.append(q)
    return out


def stats_from_quests(quests: list) -> dict:
    st = {"total": 0}
    for g, k in (("video", "video"), ("play", "play"), ("achievement", "ach")):
        st[f"{k}_total"] = st[f"{k}_done"] = st[f"{k}_active"] = 0
    k_of = {"video": "video", "play": "play", "achievement": "ach"}
    for q in quests:
        k = k_of.get(q.get("group"))
        if not k:
            continue
        done = q.get("state") == "completed"
        if q.get("state") == "expired" and not done:
            continue
        st["total"] += 1
        st[f"{k}_total"] += 1
        st[f"{k}_done" if done else f"{k}_active"] += 1
    return st
