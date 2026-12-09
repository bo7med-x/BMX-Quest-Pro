import re

_FETCH = re.compile(r"Failed to fetch quests \((\d+)\)")


def code_key(code) -> str:
    try:
        code = int(code)
    except (TypeError, ValueError):
        return "err_unknown"
    if code == 401:
        return "err_401"
    if code == 403:
        return "err_403"
    if code == 404:
        return "err_404"
    if code == 429:
        return "err_429"
    if code in (599,):
        return "err_network"
    if 500 <= code < 600:
        return "err_5xx"
    return "err_unknown"


def exc_key(exc) -> str:
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    if "timeout" in name or "timed out" in msg:
        return "err_timeout"
    if any(k in name for k in ("connection", "client", "ssl", "dns", "os")) \
            or any(k in msg for k in ("connect", "network", "name or service", "getaddrinfo", "proxy")):
        return "err_network"
    return "err_unknown"


def classify_result(text) -> tuple[str, str]:
    s = (text or "").strip()
    if not s:
        return "ok", ""
    m = _FETCH.search(s)
    if m:
        return "error", code_key(m.group(1))
    low = s.lower()
    if low.startswith("no active") or low.startswith("no matching"):
        return "info", "info_no_quests"
    if "gateway connect failed" in low:
        return "error", "err_gateway"
    if low.startswith("error"):
        return "error", "err_network"
    return "info", ""
