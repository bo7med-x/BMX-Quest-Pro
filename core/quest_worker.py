"""
Video + Play quest logic with multi-language + rate limit guard + 5-min alert.
"""
import time
import random
import json
import uuid
import base64
import asyncio
import requests
from datetime import datetime, timezone

from core.config import (
    USER_AGENT, ANDROID_USER_AGENT, PROGRESS_SYNC_EVERY,
    VIDEO_MAX_FUTURE,
)
from core.http_session import request_with_connection_retry
from core.proxy_manager import proxy_manager
from core.locales import t, DEFAULT_LANG
from core.rate_limit_guard import guard
from core import diag
from core.safety import safety, fmt_wait


# ───────────── Watchdog Cross-Check ─────────────
DISCORD_API = "https://discord.com/api/v9"

# Header names used by the achievement / discordsays flow.
_HDR_QUEST_ID = "X-Discord-Quest-ID"
_HDR_AUTH_TOKEN = "X-Auth-Token"

# Jitter factor in the video-progress timestamp formula (see _run_video_quest).
_PROGRESS_JITTER = 1.0


def _isleep(seconds: float, abort_cb=None, step: float = 0.2) -> bool:
    end = time.monotonic() + max(0.0, seconds)
    while True:
        if abort_cb and abort_cb():
            return True
        left = end - time.monotonic()
        if left <= 0:
            return False
        time.sleep(min(step, left))


async def _aisleep(seconds: float, abort_cb=None, step: float = 0.2) -> bool:
    end = time.monotonic() + max(0.0, seconds)
    while True:
        if abort_cb and abort_cb():
            return True
        left = end - time.monotonic()
        if left <= 0:
            return False
        await asyncio.sleep(min(step, left))


# ───────────── Anti-ban pacing gate ─────────────
# Called before each quest. Waits (with a live countdown) until both the
# start-delay and the completion-spacing in core.safety are satisfied.
# Returns True if the run was aborted while waiting. No-op when the user has
# explicitly disabled the safety delays in Settings.
def _gate_sync(token: str, emit, abort_cb, lang: str) -> bool:
    announced = False
    while True:
        need = safety.wait_needed(token)
        if need <= 0:
            if announced:
                emit({"type": "cooldown_end"})
            return False
        if not announced:
            announced = True
            emit({"type": "status",
                  "msg": t("status_cooldown", lang, time=fmt_wait(need))})
        emit({"type": "cooldown", "left": need})
        emit({"type": "countdown",
              "msg": t("status_cooldown", lang, time=fmt_wait(need))})
        if _isleep(min(1.0, need), abort_cb):
            emit({"type": "cooldown_end"})
            return True


async def _gate_async(token: str, emit, abort_cb, lang: str) -> bool:
    announced = False
    while True:
        need = safety.wait_needed(token)
        if need <= 0:
            if announced:
                emit({"type": "cooldown_end"})
            return False
        if not announced:
            announced = True
            emit({"type": "status",
                  "msg": t("status_cooldown", lang, time=fmt_wait(need))})
        emit({"type": "cooldown", "left": need})
        emit({"type": "countdown",
              "msg": t("status_cooldown", lang, time=fmt_wait(need))})
        if await _aisleep(min(1.0, need), abort_cb):
            emit({"type": "cooldown_end"})
            return True


DESKTOP_PROPERTIES = {
    "os": "Windows", "browser": "Discord Client", "release_channel": "stable",
    "client_version": "1.0.9236", "os_version": "10.0.19045", "os_arch": "x64",
    "app_arch": "x64", "system_locale": "en-US", "has_client_mods": False,
    "client_launch_id": str(uuid.uuid4()), "browser_user_agent": USER_AGENT,
    "browser_version": "37.6.0", "os_sdk_version": "19045",
    "client_build_number": 539951, "native_build_number": 81687,
    "client_event_source": None, "launch_signature": str(uuid.uuid4()),
    "client_heartbeat_session_id": str(uuid.uuid4()), "client_app_state": "focused",
}

ANDROID_PROPERTIES = {
    "os": "Android", "browser": "Discord Android", "device": "b0q",
    "system_locale": "en-US", "has_client_mods": False,
    "client_version": "316.11 - rn", "release_channel": "googleRelease",
    "device_vendor_id": str(uuid.uuid4()), "design_id": 2,
    "browser_user_agent": "", "browser_version": "", "os_version": "28",
    "client_build_number": 5169, "client_event_source": None,
    "client_launch_id": str(uuid.uuid4()),
    "launch_signature": "1771754995045142953", "client_app_state": "active",
    "client_heartbeat_session_id": str(uuid.uuid4()),
}


def _headers(token: str, is_android: bool = False) -> dict:
    props = ANDROID_PROPERTIES if is_android else DESKTOP_PROPERTIES
    super_props = base64.b64encode(json.dumps(props).encode()).decode()
    headers = {
        "Authorization": token,
        "accept-language": "en-US",
        "x-debug-options": "bugReporterEnabled",
        "x-discord-locale": "en-US",
        "x-discord-timezone": "Asia/Saigon",
        "User-Agent": ANDROID_USER_AGENT if is_android else USER_AGENT,
        "x-super-properties": super_props,
    }
    if not is_android:
        headers.update({
            "origin": "https://discord.com",
            "referer": "https://discord.com/channels/@me",
            "pragma": "no-cache",
            "priority": "u=1, i",
            "sec-ch-ua": '"Not)A;Brand";v="8", "Chromium";v="138"',
            "sec-ch-ua-mobile": "?0",
            "sec-ch-ua-platform": '"Windows"',
            "sec-fetch-dest": "empty",
            "sec-fetch-mode": "cors",
            "sec-fetch-site": "same-origin",
        })
    return headers


def _now_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def _parse_iso_ms(s: str) -> int:
    try:
        return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() * 1000)
    except Exception:
        return _now_ms()


def _video_info(quest: dict):
    try:
        qid = quest["id"]
        name = quest["config"]["messages"]["quest_name"]
        tasks = quest["config"].get("task_config_v2", {}).get("tasks", {})
    except (KeyError, TypeError):
        return None

    is_android = ("WATCH_VIDEO_ON_MOBILE" in tasks and "WATCH_VIDEO" not in tasks)
    if "WATCH_VIDEO" in tasks:
        ttype = "WATCH_VIDEO"
    elif "WATCH_VIDEO_ON_MOBILE" in tasks:
        ttype = "WATCH_VIDEO_ON_MOBILE"
    else:
        return None
    target = tasks[ttype].get("target")
    if not target:
        return None
    return qid, name, ttype, target, is_android

def _achievement_info(quest: dict):
    """Extract info from an ACHIEVEMENT_IN_ACTIVITY quest."""
    try:
        cfg = quest.get("config") or {}
        tasks = (cfg.get("task_config_v2") or {}).get("tasks") or {}
        if "ACHIEVEMENT_IN_ACTIVITY" not in tasks:
            return None
        qid = quest["id"]
        qname = (cfg.get("messages") or {}).get("quest_name") or "Unknown"
        app = cfg.get("application") or {}
        app_id = app.get("id")
        app_name = app.get("name") or qname
        if not app_id:
            return None
        target = tasks["ACHIEVEMENT_IN_ACTIVITY"].get("target", 1) or 1
        status = quest.get("user_status") or {}
        enrolled = bool(status.get("enrolled_at"))
        progress = 0
        if isinstance(status.get("progress"), dict):
            p = status["progress"].get("ACHIEVEMENT_IN_ACTIVITY")
            if isinstance(p, dict):
                progress = p.get("value", 0) or 0
        return qid, qname, app_id, app_name, target, enrolled, progress
    except Exception:
        return None

class _FailedResponse:
    def __init__(self, error):
        self.status_code = 599
        self.headers = {}
        self.text = str(error)
        self._error = error

    def json(self):
        raise ValueError(f"no json (599): {self._error}")

def _fetch_quest_progress(token: str, quest_id: str,
                          proxy: str | None = None) -> dict | None:
    """
    Query /quests/@me and return real progress for a specific quest.
    Returns:
      {"completed": bool, "progress": int, "type": str}  on success
      None on any failure (network, rate limit, quest not found)
    """
    resp = _api("GET", f"{DISCORD_API}/quests/@me", token, proxy=proxy)
    if resp.status_code != 200:
        return None
    try:
        quests = resp.json().get("quests", [])
    except Exception:
        return None

    for q in quests:
        if q.get("id") != quest_id:
            continue
        status = q.get("user_status") or {}
        completed = status.get("completed_at") is not None
        progress_dict = status.get("progress") or {}

        best = {"completed": completed, "progress": 0, "type": None}
        for ttype in ("WATCH_VIDEO", "WATCH_VIDEO_ON_MOBILE",
                      "PLAY_ON_DESKTOP", "ACHIEVEMENT_IN_ACTIVITY"):
            p = progress_dict.get(ttype)
            if isinstance(p, dict):
                val = p.get("value", 0) or 0
                if val > best["progress"]:
                    best["progress"] = int(val)
                    best["type"] = ttype
        return best
    return None

def _api(method: str, url: str, token: str, is_android: bool = False,
         json_body: dict | None = None, timeout: int = 10,
         max_retries: int = 1, proxy: str | None = None,
         abort_cb=None) -> requests.Response:
    headers = _headers(token, is_android)
    last_err: Exception | None = None
    bucket_key = guard.key_for(token, url)

    for attempt in range(max_retries + 1):
        if guard.wait_sync(bucket_key, abort_cb=abort_cb):
            return _FailedResponse(Exception("aborted"))

        resp = request_with_connection_retry(
            method, url,
            headers=headers,
            json_body=json_body,
            timeout=timeout,
            extra_attempts=1,
            proxy=proxy,
        )

        if resp is None:
            last_err = Exception("connection failed")
            wait = min(2 ** attempt, 10) + random.uniform(0, 1)
            print(f"[_api] ❌ {method} {url} failed — retry in {wait:.1f}s")
            if proxy:
                proxy_manager.mark_failed(proxy)
            if attempt < max_retries:
                if proxy:
                    alt = proxy_manager.alternate(proxy)
                    if alt:
                        proxy = alt
                if _isleep(wait, abort_cb):
                    return _FailedResponse(Exception("aborted"))
                continue
            diag.note(token, 599)
            return _FailedResponse(last_err)

        if resp.status_code >= 400:
            diag.note(token, resp.status_code, getattr(resp, 'text', ''))

        if proxy and resp.status_code < 500:
            proxy_manager.mark_success(proxy)

        if resp.status_code == 429:
            wait = 5.0
            try:
                body = resp.json()
                if isinstance(body, dict) and body.get("retry_after"):
                    wait = float(body["retry_after"])
            except Exception:
                pass
            if wait > 1000:
                wait /= 1000.0

            guard.trip(bucket_key, wait)

            scope = resp.headers.get("X-RateLimit-Scope", "")
            if scope == "user":
                return resp
            if attempt < max_retries:
                print(f"[_api] 429 — sleeping {wait:.1f}s (bucket={bucket_key[-24:]})")
                if _isleep(min(wait, 60), abort_cb):
                    return _FailedResponse(Exception("aborted"))
                continue
            return resp

        if 500 <= resp.status_code < 600 and attempt < max_retries:
            wait = min(2 ** attempt, 10)
            if _isleep(wait, abort_cb):
                return _FailedResponse(Exception("aborted"))
            continue

        return resp

    return _FailedResponse(last_err or Exception("unknown"))


# ----------------------------------------------------------------------
# Orbs balance (pre-flight check)
# ----------------------------------------------------------------------
ORBS_BALANCE_URL = f"{DISCORD_API}/users/@me/virtual-currency/balance"


def fetch_orbs_balance(token: str, proxy: str | None = None,
                       abort_cb=None) -> dict:
    """GET /users/@me/virtual-currency/balance -> {"ok": True, "balance": int}
    or {"ok": False, "key": <i18n error key>}."""
    resp = _api("GET", ORBS_BALANCE_URL, token, proxy=proxy, abort_cb=abort_cb)
    code = getattr(resp, "status_code", 599)
    if code == 401:
        return {"ok": False, "key": "token_invalid"}
    if code != 200:
        return {"ok": False, "key": "err_unknown", "status": code}
    try:
        data = resp.json()
        bal = int(data["balance"])
    except Exception:
        return {"ok": False, "key": "err_unknown"}
    return {"ok": True, "balance": bal}


# ----------------------------------------------------------------------
# Stats
# ----------------------------------------------------------------------
def compute_quest_stats(token: str, proxy: str | None = None) -> dict | None:
    resp = _api("GET", f"{DISCORD_API}/quests/@me", token, proxy=proxy)
    if resp.status_code == 401:
        return {"_error": "token_invalid"}
    if resp.status_code != 200:
        return None
    quests = resp.json().get("quests", [])
    now_ms = _now_ms()

    total = 0
    video_total = video_done = video_active = 0
    play_total = play_done = play_active = 0
    ach_total = ach_done = ach_active = 0

    for q in quests:
        tasks = q.get("config", {}).get("task_config_v2", {}).get("tasks", {})
        status = q.get("user_status") or {}
        completed = status.get("completed_at") is not None

        expired = False
        expires_at = q.get("config", {}).get("expires_at")
        if expires_at:
            try:
                exp_ms = int(datetime.fromisoformat(
                    expires_at.replace("Z", "+00:00")).timestamp() * 1000)
                if exp_ms <= now_ms:
                    expired = True
            except Exception:
                pass

        if expired and not completed:
            continue

        is_video = "WATCH_VIDEO" in tasks or "WATCH_VIDEO_ON_MOBILE" in tasks
        is_play = "PLAY_ON_DESKTOP" in tasks
        is_ach = "ACHIEVEMENT_IN_ACTIVITY" in tasks

        if is_video or is_play or is_ach:
            total += 1

        if is_video:
            video_total += 1
            if completed:
                video_done += 1
            else:
                video_active += 1

        elif is_play:
            play_total += 1
            if completed:
                play_done += 1
            else:
                play_active += 1

        elif is_ach:
            ach_total += 1
            if completed:
                ach_done += 1
            else:
                ach_active += 1

    return {
        "total": total,
        "video_total": video_total,
        "video_done": video_done,
        "video_active": video_active,
        "play_total": play_total,
        "play_done": play_done,
        "play_active": play_active,
        "ach_total": ach_total,
        "ach_done": ach_done,
        "ach_active": ach_active,
    }


# ----------------------------------------------------------------------
# Video quests
# ----------------------------------------------------------------------
def run_video_quests(token: str, progress_cb=None, abort_cb=None,
                     user_id: int | None = None,
                     lang: str = DEFAULT_LANG,
                     use_proxy: bool = True,
                     only_ids: set | None = None) -> str:
    proxy = proxy_manager.get_for_user(user_id) if (user_id and use_proxy) else None

    def emit(event: dict):
        if progress_cb:
            try:
                progress_cb(event)
            except Exception:
                pass

    emit({"type": "status", "msg": t("status_fetching", lang)})
    resp = _api("GET", f"{DISCORD_API}/quests/@me", token, proxy=proxy)
    if resp.status_code != 200:
        emit({"type": "finish", "done": 0, "skipped": 0, "failed": 0})
        return f"Failed to fetch quests ({resp.status_code})."

    all_quests = resp.json().get("quests", [])
    video_quests = []
    now_ms = _now_ms()

    for q in all_quests:
        info = _video_info(q)
        if not info:
            continue
        qid, qname, ttype, target, android = info
        if only_ids is not None and qid not in only_ids:
            continue
        status = q.get("user_status") or {}
        if status.get("completed_at"):
            continue
        progress = 0
        if isinstance(status.get("progress"), dict):
            progress = status["progress"].get(ttype, {}).get("value", 0) or 0
        if target and progress >= target:
            continue
        expires_at = q.get("config", {}).get("expires_at")
        if expires_at:
            try:
                exp_ms = int(datetime.fromisoformat(
                    expires_at.replace("Z", "+00:00")).timestamp() * 1000)
                if exp_ms <= now_ms:
                    continue
            except Exception:
                pass
        video_quests.append(q)

    if not video_quests:
        emit({"type": "finish", "done": 0, "skipped": 0, "failed": 0})
        return "No active video quests."

    total_q = len(video_quests)
    done = skipped = failed = processed = 0

    for i, quest in enumerate(video_quests, 1):
        if abort_cb and abort_cb():
            break
        if _gate_sync(token, emit, abort_cb, lang):
            return t("status_cancelled", lang)
        safety.mark_start(token)
        info = _video_info(quest)
        if not info:
            continue
        qid, qname, ttype, target, android = info
        status = quest.get("user_status") or {}

        current_progress = 0
        if isinstance(status.get("progress"), dict):
            current_progress = status["progress"].get(ttype, {}).get("value", 0) or 0

        emit({"type": "quest_start", "index": i, "total": total_q,
              "name": qname, "current": int(current_progress), "target": int(target)})

        if not status.get("enrolled_at"):
            r = _api("POST", f"{DISCORD_API}/quests/{qid}/enroll", token,
                     android, {"location": 11, "is_targeted": False}, proxy=proxy,
                     abort_cb=abort_cb)
            if abort_cb and abort_cb():
                return t("status_cancelled", lang)
            if r.status_code >= 400:
                emit({"type": "quest_end", "index": i, "total": total_q,
                      "name": qname, "result": "skipped"})
                skipped += 1
                processed += 1
                continue
            try:
                resp_data = r.json()
                new_status = resp_data.get("user_status") or resp_data
                enr_str = new_status.get("enrolled_at")
                enrolled_at = _parse_iso_ms(enr_str) if enr_str else _now_ms()
            except Exception:
                enrolled_at = _now_ms()
        else:
            enrolled_at = _parse_iso_ms(status["enrolled_at"])

        progress = 0
        if isinstance(status.get("progress"), dict):
            progress = status["progress"].get(ttype, {}).get("value", 0) or 0
        if progress >= target:
            emit({"type": "quest_end", "index": i, "total": total_q,
                  "name": qname, "result": "done"})
            done += 1
            processed += 1
            continue

        seconds_done = progress
        max_future = VIDEO_MAX_FUTURE
        speed = 7
        interval = 7
        broke = False
        notified_5min = False
        last_sync = time.time()
        SYNC_EVERY = PROGRESS_SYNC_EVERY

        while True:
            if _isleep(interval + random.uniform(-1.5, 2.0), abort_cb):
                return t("status_cancelled", lang)

            if time.time() - last_sync >= SYNC_EVERY:
                last_sync = time.time()
                real = _fetch_quest_progress(token, qid, proxy=proxy)
                if real is not None:
                    if real["completed"]:
                        emit({"type": "quest_progress", "index": i, "total": total_q,
                              "name": qname, "current": int(target),
                              "target": int(target)})
                        break
                    real_prog = real["progress"]
                    if abs(real_prog - seconds_done) > 30:
                        print(f"[sync] video {qid}: local={seconds_done} "
                              f"real={real_prog} — resync")
                        seconds_done = real_prog
                        emit({"type": "quest_progress", "index": i, "total": total_q,
                              "name": qname, "current": int(real_prog),
                              "target": int(target)})
                else:
                    print(f"[sync] video {qid}: fetch failed")

            now = _now_ms()
            allowed = int((now - enrolled_at) / 1000) + max_future
            diff = allowed - seconds_done
            ts = seconds_done + speed

            if diff >= speed:
                r = _api("POST", f"{DISCORD_API}/quests/{qid}/video-progress",
                         token, android,
                         {"timestamp": min(target, ts + random.random() * _PROGRESS_JITTER)},
                         proxy=proxy, abort_cb=abort_cb)
                if abort_cb and abort_cb():
                    return t("status_cancelled", lang)
                if r.status_code == 404:
                    emit({"type": "quest_end", "index": i, "total": total_q,
                          "name": qname, "result": "skipped"})
                    skipped += 1
                    processed += 1
                    broke = True
                    break
                if r.status_code >= 400:
                    emit({"type": "quest_end", "index": i, "total": total_q,
                          "name": qname, "result": "failed"})
                    failed += 1
                    processed += 1
                    broke = True
                    break

                seconds_done = min(target, ts)
                emit({"type": "quest_progress", "index": i, "total": total_q,
                      "name": qname, "current": int(seconds_done),
                      "target": int(target)})

                remaining = target - seconds_done
                if not notified_5min and 0 < remaining <= 300:
                    notified_5min = True
                    emit({"type": "quest_almost_done", "remaining": int(remaining)})

            if ts >= target:
                break

        if broke:
            continue

        safety.mark_done(token)
        emit({"type": "quest_end", "index": i, "total": total_q,
              "name": qname, "result": "done"})
        done += 1
        processed += 1

    emit({"type": "finish", "done": done, "skipped": skipped, "failed": failed,
          "processed": processed, "total": total_q})
    return f"Done: {done} | Skipped: {skipped} | Failed: {failed}"


# ----------------------------------------------------------------------
# Play quests
# ----------------------------------------------------------------------
async def run_play_quests(token: str, progress_cb=None, abort_cb=None,
                          target_quest_id: str = None,
                          user_id: int | None = None,
                          lang: str = DEFAULT_LANG,
                          use_proxy: bool = True,
                          only_ids: set | None = None) -> str:
    from core.gateway_presence import GatewayPresence

    proxy = proxy_manager.get_for_user(user_id) if (user_id and use_proxy) else None

    async def _api_async(*args, **kwargs):
        kwargs["proxy"] = proxy
        kwargs.setdefault("timeout", 10)
        kwargs.setdefault("max_retries", 1)
        kwargs.setdefault("abort_cb", abort_cb)
        return await asyncio.to_thread(_api, *args, **kwargs)

    def emit(event: dict):
        if progress_cb:
            try:
                progress_cb(event)
            except Exception:
                pass

    emit({"type": "status", "msg": t("status_gateway", lang)})
    gw = GatewayPresence(token, USER_AGENT, proxy=proxy)
    try:
        await gw.connect()
    except Exception as e:
        emit({"type": "finish", "done": 0, "skipped": 0, "failed": 0})
        return f"Gateway connect failed: {e}"

    try:
        emit({"type": "status", "msg": t("status_fetching_play", lang)})
        resp = await _api_async("GET", f"{DISCORD_API}/quests/@me", token)
        if resp.status_code != 200:
            return f"Failed to fetch quests ({resp.status_code})."

        quests = resp.json().get("quests", [])
        play_quests = []
        now_ms = _now_ms()

        for q in quests:
            tasks = q.get("config", {}).get("task_config_v2", {}).get("tasks", {})
            if "PLAY_ON_DESKTOP" not in tasks:
                continue
            if target_quest_id and q["id"] != target_quest_id:
                continue
            if only_ids is not None and q["id"] not in only_ids:
                continue
            status = q.get("user_status") or {}
            if status.get("completed_at"):
                continue
            expires_at = q.get("config", {}).get("expires_at")
            if expires_at:
                try:
                    exp_ms = int(datetime.fromisoformat(
                        expires_at.replace("Z", "+00:00")).timestamp() * 1000)
                    if exp_ms <= now_ms:
                        continue
                except Exception:
                    pass
            play_quests.append(q)

        if not play_quests:
            return "No matching play quests."

        total_q = len(play_quests)
        emit({"type": "status", "msg": t("status_found_play", lang, n=total_q)})

        done = skipped = failed = processed = 0

        for i, quest in enumerate(play_quests, 1):
            if abort_cb and abort_cb():
                break
            if await _gate_async(token, emit, abort_cb, lang):
                break
            safety.mark_start(token)

            qid = quest["id"]
            qname = quest["config"]["messages"]["quest_name"]
            app_id = quest["config"]["application"]["id"]
            app_name = quest["config"]["application"]["name"]
            target = quest["config"]["task_config_v2"]["tasks"]["PLAY_ON_DESKTOP"]["target"]
            status = quest.get("user_status") or {}

            progress = 0
            if isinstance(status.get("progress"), dict):
                t_ = status["progress"].get("PLAY_ON_DESKTOP")
                if isinstance(t_, dict):
                    progress = t_.get("value", 0) or 0

            emit({"type": "quest_start", "index": i, "total": total_q,
                  "name": qname, "current": int(progress), "target": int(target)})

            if not status.get("enrolled_at"):
                async def _do_enroll():
                    return await _api_async(
                        "POST", f"{DISCORD_API}/quests/{qid}/enroll",
                        token, False, {"location": 11, "is_targeted": False},
                    )
                r = await _do_enroll()
                if r.status_code == 429:
                    wait = 5.0
                    try:
                        body = r.json()
                        if isinstance(body, dict) and body.get("retry_after"):
                            wait = float(body["retry_after"])
                            if wait > 1000:
                                wait /= 1000.0
                    except Exception:
                        pass
                    if await _aisleep(max(wait, 3.0) + 1.5, abort_cb):
                        break
                    r = await _do_enroll()
                if r.status_code in (404, 429):
                    emit({"type": "quest_end", "index": i, "total": total_q,
                          "name": qname, "result": "skipped"})
                    skipped += 1
                    processed += 1
                    if r.status_code == 429:
                        if await _aisleep(5, abort_cb):
                            break
                    continue
                if r.status_code >= 400:
                    emit({"type": "quest_end", "index": i, "total": total_q,
                          "name": qname, "result": "failed"})
                    failed += 1
                    processed += 1
                    continue
                if await _aisleep(4, abort_cb):
                    break

            if progress >= target:
                emit({"type": "quest_end", "index": i, "total": total_q,
                      "name": qname, "result": "done"})
                done += 1
                processed += 1
                continue

            try:
                await gw.set_activity(app_name, str(app_id))
                emit({"type": "status", "msg": t("status_playing", lang, name=app_name)})
            except Exception as e:
                print(f"[play] set_activity FAILED: {e}")

            if await _aisleep(10, abort_cb):
                await gw.clear_activity()
                return t("status_cancelled", lang)

            interval = 20
            max_iterations = 90
            broke = False
            notified_5min = False
            last_sync = time.time()
            SYNC_EVERY = PROGRESS_SYNC_EVERY

            for _ in range(1, max_iterations + 1):
                if abort_cb and abort_cb():
                    await gw.clear_activity()
                    return t("status_cancelled", lang)

                if time.time() - last_sync >= SYNC_EVERY:
                    last_sync = time.time()
                    try:
                        real = await asyncio.to_thread(
                            _fetch_quest_progress, token, qid, proxy
                        )
                    except Exception as e:
                        print(f"[sync] play {qid} error: {e}")
                        real = None
                    if real is None:
                        print(f"[sync] play {qid}: fetch failed")
                    elif real["completed"]:
                        emit({"type": "quest_progress", "index": i, "total": total_q,
                              "name": qname, "current": int(target),
                              "target": int(target)})
                        break

                r = await _api_async("POST", f"{DISCORD_API}/quests/{qid}/heartbeat",
                     token, False, {"application_id": app_id, "terminal": False})
                if abort_cb and abort_cb():
                    await gw.clear_activity()
                    return t("status_cancelled", lang)

                if r.status_code == 429:
                    wait = float(r.headers.get("Retry-After", "15"))
                    await _aisleep(wait, abort_cb)
                    continue
                if r.status_code >= 400:
                    emit({"type": "quest_end", "index": i, "total": total_q,
                          "name": qname, "result": "failed"})
                    failed += 1
                    processed += 1
                    broke = True
                    break

                try:
                    data = r.json()
                except Exception:
                    await _aisleep(interval, abort_cb)
                    continue

                prog = 0
                if isinstance(data.get("progress"), dict):
                    t_ = data["progress"].get("PLAY_ON_DESKTOP")
                    if isinstance(t_, dict):
                        prog = t_.get("value", 0) or 0

                emit({"type": "quest_progress", "index": i, "total": total_q,
                      "name": qname, "current": int(prog), "target": int(target)})

                remaining = target - prog
                if not notified_5min and 0 < remaining <= 300:
                    notified_5min = True
                    emit({"type": "quest_almost_done", "remaining": int(remaining)})

                if data.get("completed_at") or prog >= target:
                    break

                await _aisleep(interval, abort_cb)

            try:
                await gw.clear_activity()
            except Exception:
                pass

            if abort_cb and abort_cb():
                return t("status_cancelled", lang)

            if broke:
                continue

            try:
                await _api_async("POST", f"{DISCORD_API}/quests/{qid}/heartbeat",
                 token, False, {"application_id": app_id, "terminal": True})
            except Exception:
                pass

            safety.mark_done(token)
            emit({"type": "quest_end", "index": i, "total": total_q,
                  "name": qname, "result": "done"})
            done += 1
            processed += 1

        emit({"type": "finish", "done": done, "skipped": skipped,
              "failed": failed, "processed": processed, "total": total_q})
        return f"Done: {done} | Skipped: {skipped} | Failed: {failed}"

    finally:
        try:
            await gw.close()
        except Exception:
            pass

# ----------------------------------------------------------------------
# Achievement quests (ACHIEVEMENT_IN_ACTIVITY) — OAuth2 full flow
# ----------------------------------------------------------------------
async def run_achievement_quests(token: str, progress_cb=None, abort_cb=None,
                                  user_id: int | None = None,
                                  lang: str = DEFAULT_LANG,
                                  use_proxy: bool = True,
                                  only_ids: set | None = None) -> str:
    
    import aiohttp
    from urllib.parse import urlencode, urlparse, parse_qs

    proxy = proxy_manager.get_for_user(user_id) if (user_id and use_proxy) else None

    def emit(event: dict):
        if progress_cb:
            try:
                progress_cb(event)
            except Exception:
                pass

    def _h(with_props: bool = True) -> dict:
        h = {
            "Authorization": token,
            "accept-language": "en-US",
            "x-debug-options": "bugReporterEnabled",
            "x-discord-locale": "en-US",
            "x-discord-timezone": "Asia/Riyadh",
            "User-Agent": USER_AGENT,
            "origin": "https://discord.com",
            "referer": "https://discord.com/channels/@me",
        }
        if with_props:
            h["x-super-properties"] = base64.b64encode(
                json.dumps(DESKTOP_PROPERTIES).encode()
            ).decode()
        return h

    emit({"type": "status", "msg": t("status_fetching_achievements", lang)})

    try:
        async with aiohttp.ClientSession() as session:
            # 1. Fetch quests
            try:
                async with session.get(
                    f"{DISCORD_API}/quests/@me",
                    headers=_h(),
                    proxy=proxy,
                    timeout=aiohttp.ClientTimeout(total=15),
                ) as r:
                    if r.status != 200:
                        emit({"type": "finish", "done": 0, "skipped": 0, "failed": 0})
                        return f"Failed to fetch quests ({r.status})."
                    data = await r.json()
                    quests = data.get("quests", [])
            except Exception as e:
                emit({"type": "finish", "done": 0, "skipped": 0, "failed": 0})
                return f"Error: {e}"

            # 2. Filter ACHIEVEMENT quests (same as video/play)
            targets = []
            now_ms = _now_ms()
            for q in quests:
                info = _achievement_info(q)
                if not info:
                    continue
                _, _, _, _, target, _, progress = info
                if only_ids is not None and q.get("id") not in only_ids:
                    continue
                status = q.get("user_status") or {}

                if status.get("completed_at"):
                    continue

                if target and progress >= target:
                    continue

                expires_at = q.get("config", {}).get("expires_at")
                if expires_at:
                    try:
                        exp_ms = int(datetime.fromisoformat(
                            expires_at.replace("Z", "+00:00")).timestamp() * 1000)
                        if exp_ms <= now_ms:
                            continue
                    except Exception:
                        pass

                targets.append(q)

            if not targets:
                emit({"type": "finish", "done": 0, "skipped": 0, "failed": 0})
                return "No active achievement quests."

            total_q = len(targets)
            done = skipped = failed = processed = 0

            for i, quest in enumerate(targets, 1):
                if abort_cb and abort_cb():
                    break
                if await _gate_async(token, emit, abort_cb, lang):
                    break
                safety.mark_start(token)

                info = _achievement_info(quest)
                if not info:
                    continue
                qid, qname, app_id, app_name, target, enrolled, progress = info

                emit({
                    "type": "quest_start", "index": i, "total": total_q,
                    "name": qname, "current": int(progress), "target": target,
                })

                # ── Enroll ──────────────────────────────────────
                if not enrolled:
                    ok_enroll = False
                    try:
                        async with session.post(
                            f"{DISCORD_API}/quests/{qid}/enroll",
                            headers=_h(),
                            json={"location": 11, "is_targeted": False},
                            proxy=proxy,
                            timeout=aiohttp.ClientTimeout(total=15),
                        ) as r:
                            ok_enroll = r.status in (200, 201, 204)
                            if not ok_enroll:
                                diag.note(token, r.status, await r.text())
                    except Exception as e:
                        print(f"[achievement] enroll error: {e}")

                    if not ok_enroll:
                        emit({"type": "quest_end", "index": i,
                              "total": total_q, "name": qname,
                              "result": "skipped"})
                        skipped += 1
                        processed += 1
                        continue
                    await asyncio.sleep(2)

                if abort_cb and abort_cb():
                    break

                # ── OAuth2 authorize ────────────────────────────
                auth_code = None
                try:
                    url = f"{DISCORD_API}/oauth2/authorize"
                    params = {
                        "response_type": "code",
                        "client_id": app_id,
                        "scope": "identify applications.commands applications.entitlements",
                        "state": "",
                    }
                    body = {
                        "permissions": "0",
                        "authorize": True,
                        "integration_type": 1,
                        "location_context": {
                            "guild_id": "10000",
                            "channel_id": "10000",
                            "channel_type": 10000,
                        },
                    }
                    full = f"{url}?{urlencode(params)}"
                    async with session.post(
                        full, headers=_h(), json=body,
                        proxy=proxy,
                        timeout=aiohttp.ClientTimeout(total=15),
                    ) as r:
                        if r.status >= 400:
                            diag.note(token, r.status, await r.text())
                        if r.status in (200, 201):
                            data = await r.json()
                            loc = data.get("location", "")
                            if loc:
                                parsed = urlparse(loc)
                                auth_code = parse_qs(parsed.query).get("code", [None])[0]
                        elif r.status == 403:
                            try:
                                err = await r.json()
                                if err.get("code") == 50165:
                                    print(
                                        f"[achievement] account restricted for "
                                        f"quest {qid} (code 50165)"
                                    )
                                    emit({
                                        "type": "account_standing",
                                        "message": "Account restricted by Discord",
                                    })
                            except Exception:
                                pass
                except Exception as e:
                    print(f"[achievement] oauth error: {e}")

                if not auth_code:
                    emit({"type": "quest_end", "index": i, "total": total_q,
                          "name": qname, "result": "failed"})
                    failed += 1
                    processed += 1
                    continue

                await asyncio.sleep(1)

                # ── Proxy ticket ────────────────────────────────
                ticket = None
                try:
                    async with session.post(
                        f"{DISCORD_API}/applications/{app_id}/proxy-tickets",
                        headers=_h(), json={},
                        proxy=proxy,
                        timeout=aiohttp.ClientTimeout(total=15),
                    ) as r:
                        if r.status >= 400:
                            diag.note(token, r.status, await r.text())
                        if r.status == 200:
                            data = await r.json()
                            ticket = data.get("ticket")
                except Exception as e:
                    print(f"[achievement] ticket error: {e}")

                if not ticket:
                    emit({"type": "quest_end", "index": i, "total": total_q,
                          "name": qname, "result": "failed"})
                    failed += 1
                    processed += 1
                    continue

                referrer = (
                    f"https://{app_id}.discordsays.com/"
                    f"?instance_id=example-cl-instance&platform=desktop"
                    f"&discord_proxy_ticket={ticket}"
                )

                # ── Discord Says authorize ──────────────────────
                x_auth = None
                try:
                    async with session.post(
                        f"https://{app_id}.discordsays.com/.proxy/acf/authorize",
                        headers={
                            "Content-Type": "application/json",
                            _HDR_QUEST_ID: qid,
                            "Referer": referrer,
                            "User-Agent": USER_AGENT,
                        },
                        json={"code": auth_code},
                        proxy=proxy,
                        timeout=aiohttp.ClientTimeout(total=15),
                    ) as r:
                        if r.status >= 400:
                            diag.note(token, r.status, await r.text())
                        if r.status == 200:
                            data = await r.json()
                            x_auth = data.get("token")
                except Exception as e:
                    print(f"[achievement] discordsays auth error: {e}")

                if not x_auth:
                    emit({"type": "quest_end", "index": i, "total": total_q,
                          "name": qname, "result": "failed"})
                    failed += 1
                    processed += 1
                    continue

                await asyncio.sleep(1)

                # ── Send progress ───────────────────────────────
                progress_ok = False
                try:
                    async with session.post(
                        f"https://{app_id}.discordsays.com/.proxy/acf/quest/progress",
                        headers={
                            "Content-Type": "application/json",
                            _HDR_AUTH_TOKEN: x_auth,
                            _HDR_QUEST_ID: qid,
                            "Referer": referrer,
                            "User-Agent": USER_AGENT,
                        },
                        json={
                            "quest_id": qid,
                            "progress": target,
                        },
                        proxy=proxy,
                        timeout=aiohttp.ClientTimeout(total=15),
                    ) as r:
                        progress_ok = (r.status == 200)
                        if not progress_ok:
                            diag.note(token, r.status, await r.text())
                            try:
                                err_body = await r.text()
                                print(
                                    f"[achievement] progress HTTP {r.status}: "
                                    f"{err_body[:300]}"
                                )
                            except Exception:
                                print(f"[achievement] progress HTTP {r.status}")
                except Exception as e:
                    print(f"[achievement] progress error: {e}")

                await asyncio.sleep(1)

                # ── Deauthorize ─────────────────────────────────
                try:
                    async with session.get(
                        f"{DISCORD_API}/oauth2/tokens",
                        headers=_h(with_props=False),
                        proxy=proxy,
                        timeout=aiohttp.ClientTimeout(total=15),
                    ) as r:
                        if r.status == 200:
                            tokens = await r.json()
                            for tk in tokens:
                                if (tk.get("application") or {}).get("id") == app_id:
                                    await session.delete(
                                        f"{DISCORD_API}/oauth2/tokens/{tk['id']}",
                                        headers=_h(with_props=False),
                                        proxy=proxy,
                                        timeout=aiohttp.ClientTimeout(total=15),
                                    )
                                    break
                except Exception:
                    pass

                if progress_ok:
                    safety.mark_done(token)
                    emit({"type": "quest_end", "index": i, "total": total_q,
                          "name": qname, "result": "done"})
                    done += 1
                else:
                    emit({"type": "quest_end", "index": i, "total": total_q,
                          "name": qname, "result": "failed"})
                    failed += 1
                processed += 1

                await asyncio.sleep(2)

            emit({"type": "finish", "done": done, "skipped": skipped,
                  "failed": failed, "processed": processed, "total": total_q})
            return f"Done: {done} | Skipped: {skipped} | Failed: {failed}"

    except Exception as e:
        emit({"type": "finish", "done": 0, "skipped": 0, "failed": 0})
        return f"Error: {type(e).__name__}: {e}"