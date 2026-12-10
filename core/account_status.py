"""Read-only account health: Orbs, standing, violations, quest block, security."""
from datetime import datetime, timezone

from core.quest_worker import DISCORD_API, _api, fetch_orbs_balance

# Safety Hub is not part of Discord's public API; unknown values are shown as "unavailable".
STANDING = {100: "good", 200: "limited", 300: "very_limited", 400: "at_risk", 500: "suspended"}


def _future(iso):
    try:
        d = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return d if d > datetime.now(timezone.utc) else None
    except Exception:
        return None


def _get(path, token, proxy):
    r = _api("GET", f"{DISCORD_API}{path}", token, proxy=proxy)
    if r.status_code != 200:
        return None
    try:
        data = r.json()
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def quest_block(token, proxy=None):
    """Local date text if Discord has blocked quest enrollment, '' if not, None if unknown."""
    data = _get("/quests/@me", token, proxy)
    if data is None:
        return None
    until = _future(data.get("quest_enrollment_blocked_until"))
    return until.astimezone().strftime("%Y-%m-%d %H:%M") if until else ""


def _local(iso):
    try:
        d = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return d.astimezone().strftime("%Y-%m-%d")
    except Exception:
        return ""


def violations(hub):
    """Active violations as [{"text", "until"}] (expired ones are skipped)."""
    out = []
    for c in (hub.get("classifications") or []) + (hub.get("guild_classifications") or []):
        if not isinstance(c, dict):
            continue
        exp = c.get("max_expiration_time")
        if exp and not _future(exp):
            continue
        out.append({"text": str(c.get("description") or ""), "until": _local(exp) if exp else ""})
    return out


def security(token, proxy=None):
    me = _get("/users/@me", token, proxy)
    if me is None:
        return None
    return {"email": bool(me.get("verified")), "mfa": bool(me.get("mfa_enabled")),
            "phone": bool(me.get("phone"))}


def account_status(token, proxy=None):
    bal = fetch_orbs_balance(token, proxy)
    out = {"balance": bal.get("balance") if bal.get("ok") else None,
           "token_invalid": bal.get("key") == "token_invalid",
           "standing": None, "violations": None, "blocked": None, "security": None}
    if out["token_invalid"]:
        return out
    hub = _get("/safety-hub/@me", token, proxy)
    if hub:
        out["standing"] = STANDING.get((hub.get("account_standing") or {}).get("state"))
        out["violations"] = violations(hub)
    out["security"] = security(token, proxy)
    out["blocked"] = quest_block(token, proxy)
    return out
