import ipaddress
import re
from urllib.parse import quote, unquote

SUPPORTED = ("http", "https")
KNOWN = ("http", "https", "socks4", "socks5", "socks5h")
_HOST = re.compile(r"^(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9\-]{0,61}[A-Za-z0-9])?\.)*[A-Za-z0-9]([A-Za-z0-9\-]{0,61}[A-Za-z0-9])?$")


def _valid_host(h: str) -> bool:
    try:
        ipaddress.ip_address(h)
        return True
    except ValueError:
        return bool(_HOST.match(h))


def _valid_port(p: str) -> bool:
    return p.isdigit() and 1 <= int(p) <= 65535


def parse_line(line: str, default_scheme: str = "http"):
    s = (line or "").strip().strip("\"'")
    if not s or s.startswith("#"):
        return None, "empty"

    scheme = default_scheme
    m = re.match(r"^([A-Za-z0-9]+)://(.*)$", s)
    if m:
        scheme, s = m.group(1).lower(), m.group(2)
        if scheme not in KNOWN:
            return None, "scheme"
    s = s.rstrip("/")

    user = pwd = None
    if "@" in s:
        cred, _, hp = s.rpartition("@")
        if ":" in cred:
            user, _, pwd = cred.partition(":")
        else:
            user = cred
        parts = hp.split(":")
        if len(parts) != 2:
            return None, "format"
        host, port = parts
        user, pwd = unquote(user or ""), unquote(pwd or "")
    else:
        parts = s.split(":")
        if len(parts) == 2:
            host, port = parts
        elif len(parts) == 4:
            if _valid_port(parts[1]) and _valid_host(parts[0]):
                host, port, user, pwd = parts
            elif _valid_port(parts[3]) and _valid_host(parts[2]):
                user, pwd, host, port = parts
            else:
                return None, "format"
        else:
            return None, "format"

    host = host.strip()
    if not _valid_host(host):
        return None, "host"
    if not _valid_port(port):
        return None, "port"

    auth = ""
    if user:
        auth = quote(user, safe="") + (":" + quote(pwd, safe="") if pwd else "") + "@"
    return f"{scheme}://{auth}{host}:{int(port)}", None


def _sort_key(url: str):
    m = re.match(r"^([a-z0-9]+)://(?:[^@]*@)?([^:]+):(\d+)$", url)
    scheme, host, port = (m.group(1), m.group(2), int(m.group(3))) if m else ("", url, 0)
    try:
        ip = ipaddress.ip_address(host)
        hk = (0, ip.version, int(ip), "")
    except ValueError:
        hk = (1, 0, 0, host.lower())
    return (KNOWN.index(scheme) if scheme in KNOWN else 99, hk, port)


def parse_many(lines, existing=(), default_scheme: str = "http") -> dict:
    seen_new, existing = set(), set(existing)
    good, dup, invalid, unsupported, exists = [], 0, [], [], 0
    for raw in lines:
        url, why = parse_line(raw, default_scheme)
        if why == "empty":
            continue
        if why:
            invalid.append((raw.strip(), why))
            continue
        scheme = url.split("://", 1)[0]
        if scheme not in SUPPORTED:
            unsupported.append(url)
            continue
        if url in existing:
            exists += 1
        elif url in seen_new:
            dup += 1
        else:
            seen_new.add(url)
            good.append(url)
    good.sort(key=_sort_key)
    return {"good": good, "duplicates": dup, "invalid": invalid,
            "unsupported": unsupported, "exists": exists}
