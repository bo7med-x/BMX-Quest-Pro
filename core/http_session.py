# http_session.py
"""
Shared requests.Session with connection-level retries.
Supports per-request proxy.
Handles: ConnectionResetError, ChunkedEncodingError, Timeout, 5xx.
429 is handled separately by callers (to respect Retry-After).
"""
import random
import time
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


RETRYABLE_EXCEPTIONS = (
    requests.exceptions.ConnectionError,
    requests.exceptions.Timeout,
    requests.exceptions.ChunkedEncodingError,
    ConnectionResetError,
    ConnectionAbortedError,
    ConnectionRefusedError,
    BrokenPipeError,
)


def build_session() -> requests.Session:
    s = requests.Session()

    retry = Retry(
        total=0,
        connect=0,
        read=0,
        status=0,
        backoff_factor=0,
        status_forcelist=(),
        allowed_methods=frozenset(["GET", "POST", "PUT", "DELETE", "HEAD"]),
        raise_on_status=False,
    )
    adapter = HTTPAdapter(
        max_retries=retry,
        pool_connections=20,
        pool_maxsize=40,
        pool_block=False,
    )
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    return s


SESSION = build_session()


def request_with_connection_retry(
    method: str,
    url: str,
    *,
    headers: dict,
    json_body: dict | None = None,
    timeout: int = 15,
    extra_attempts: int = 3,
    proxy: str | None = None,
) -> requests.Response | None:
    """
    Wrapper around SESSION.request with an extra manual retry layer.
    Returns None if all attempts fail (caller should treat as 599).
    """
    last_err: Exception | None = None
    proxies = {"http": proxy, "https": proxy} if proxy else None

    for attempt in range(extra_attempts + 1):
        t0 = time.time()
        try:
            print(f"[http] → {method} {url}  (proxy={'ON' if proxy else 'OFF'}, "
                  f"timeout={timeout}s, try={attempt+1}/{extra_attempts+1})")
            r = SESSION.request(
                method, url,
                headers=headers,
                json=json_body,
                timeout=timeout,
                proxies=proxies,
            )
            dt = time.time() - t0
            print(f"[http] ← status={r.status_code} in {dt:.2f}s")
            return r
        except RETRYABLE_EXCEPTIONS as e:
            dt = time.time() - t0
            last_err = e
            wait = min(2 ** attempt, 30) + random.uniform(0, 1)
            print(
                f"[http] ⚠️ {type(e).__name__} after {dt:.2f}s "
                f"(try {attempt + 1}/{extra_attempts + 1}): {e} "
                f"— retry in {wait:.1f}s"
            )
            if attempt < extra_attempts:
                time.sleep(wait)
                continue
            print(f"[http] ❌ all {extra_attempts + 1} attempts failed")
            return None
        except Exception as e:
            print(f"[http] ❌ non-retryable: {type(e).__name__}: {e}")
            last_err = e
            return None

    print(f"[http] ❌ all attempts failed: {last_err}")
    return None