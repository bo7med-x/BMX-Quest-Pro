"""Remembers the last Discord error per account so the UI can explain it."""
_last: dict = {}


def note(token, status, body=""):
    body = str(body).lower()
    kind = None
    if "captcha" in body:
        kind = "err_captcha"
    elif "50165" in body:
        kind = "err_restricted"
    elif "40002" in body:
        kind = "err_verify"
    _last[token] = (int(status), kind)


def pop(token):
    return _last.pop(token, None)
