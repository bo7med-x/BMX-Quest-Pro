"""Check for and download app updates from the GitHub Releases of the project repository.

Flow:
  1) fetch_latest()      asks GitHub for the latest Release (not a pre-release, not a draft).
                         Returns a ReleaseInfo if its tag is newer than the running version, else None.
  2) download(...)       downloads the Inno Setup installer (.exe) with progress, checks the size and
                         SHA-256, and leaves it in %TEMP%\\BMXQuestPro_Update\\.
  3) launch_installer()  runs the installer silently over the current install folder. The UI closes the
                         app, the installer replaces the program files and starts the app again.
                         User data (database, key, proxies, ...) is kept.

To publish: build the installer (build.bat), then attach installer_out\\BMX_Setup_<version>.exe to a
GitHub Release tagged v<version> (the first .exe asset is used).
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import requests

from core.downloader import Control, DownloadError, Downloader
from core.config import BASE_DIR
from core.version import APP_VERSION, GITHUB_REPO

API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
CHECK_TIMEOUT = 10
_HEADERS = {
    "Accept": "application/vnd.github+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": f"BMX-Quest-Pro/{APP_VERSION}",
}
_PKG_RE = re.compile(r"\.exe$", re.I)
_SAFE_NAME = re.compile(r"^[\w.\- ]+\.exe$")
_ALLOWED_HOSTS = ("https://github.com/", "https://objects.githubusercontent.com/",
                  "https://release-assets.githubusercontent.com/")


class UpdateError(Exception):
    """code: network | rate | http | bad | noasset | size | hash | pkg | cancelled | io"""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(code if not detail else f"{code}: {detail}")
        self.code = code


@dataclass
class ReleaseInfo:
    version: str          # "2.6.1" (without the leading v)
    tag: str
    notes: str
    asset_name: str
    url: str
    size: int
    sha256: str           # "" when not available
    page: str             # URL of the Release page


# ───────────────────────── versions ─────────────────────────
def parse_version(s: str) -> tuple[int, ...]:
    m = re.match(r"^\s*[vV]?(\d+(?:\.\d+)*)", s or "")
    if not m:
        raise ValueError(f"bad version: {s!r}")
    return tuple(int(x) for x in m.group(1).split("."))


def is_newer(remote: str, local: str = APP_VERSION) -> bool:
    a, b = parse_version(remote), parse_version(local)
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


# ───────────────────────── check ─────────────────────────
def _pick_asset(assets: list[dict]) -> dict | None:
    cands = [a for a in assets if _PKG_RE.search(a.get("name", ""))
             and a.get("browser_download_url", "").startswith(_ALLOWED_HOSTS)]
    cands.sort(key=lambda a: "setup" not in a.get("name", "").lower())   # prefer *Setup*.exe
    return cands[0] if cands else None


def _sha_from_asset(asset: dict, assets: list[dict]) -> str:
    """SHA-256 from the asset `digest` field (computed by GitHub), or from a sibling <name>.sha256 file."""
    d = str(asset.get("digest") or "")
    if d.lower().startswith("sha256:") and re.fullmatch(r"[0-9a-fA-F]{64}", d[7:]):
        return d[7:].lower()
    for a in assets:
        if a.get("name", "").lower() == asset["name"].lower() + ".sha256":
            try:
                r = requests.get(a["browser_download_url"], timeout=CHECK_TIMEOUT, headers=_HEADERS)
                m = re.search(r"\b[0-9a-fA-F]{64}\b", r.text)
                if r.ok and m:
                    return m.group(0).lower()
            except requests.RequestException:
                pass
    return ""


def fetch_latest() -> ReleaseInfo | None:
    """None = already on the latest version. Raises UpdateError if the check itself fails."""
    try:
        r = requests.get(API_URL, timeout=CHECK_TIMEOUT, headers=_HEADERS)
    except requests.RequestException as e:
        raise UpdateError("network", str(e)) from e
    if r.status_code == 404:
        return None                               # no release published yet
    if r.status_code in (403, 429):
        raise UpdateError("rate")
    if not r.ok:
        raise UpdateError("http", str(r.status_code))
    try:
        j = r.json()
        tag = str(j["tag_name"])
        ver = ".".join(map(str, parse_version(tag)))
    except (ValueError, KeyError, TypeError) as e:
        raise UpdateError("bad", str(e)) from e
    if not is_newer(ver):
        return None
    assets = j.get("assets") or []
    asset = _pick_asset(assets)
    if asset is None:
        raise UpdateError("noasset")
    name = str(asset["name"])
    if not _SAFE_NAME.match(name):
        raise UpdateError("bad", "asset name")
    return ReleaseInfo(
        version=ver, tag=tag, notes=str(j.get("body") or "").strip(), asset_name=name,
        url=asset["browser_download_url"], size=int(asset.get("size") or 0),
        sha256=_sha_from_asset(asset, assets), page=str(j.get("html_url") or ""),
    )


# ───────────────────────── download + launch ─────────────────────────
def update_dir() -> Path:
    return Path(tempfile.gettempdir()) / "BMXQuestPro_Update"


def cleanup() -> None:
    """Remove leftovers of finished updates; keep a recent resumable partial download."""
    d = update_dir()
    if not d.is_dir():
        return
    now = time.time()
    for f in d.glob("*"):
        try:
            keep = (f.name.endswith(".part") or f.name.endswith(".part.json")) and now - f.stat().st_mtime < 3 * 86400
            if not keep:
                f.unlink()
        except OSError:
            pass
    try:
        d.rmdir()
    except OSError:
        pass


def _sha256_file(path: Path, on_progress: Callable[[int, int], None], ctl: Control) -> str:
    h = hashlib.sha256()
    total = path.stat().st_size
    done = 0
    with open(path, "rb") as f:
        while True:
            if ctl.cancelled:
                raise UpdateError("cancelled")
            buf = f.read(1024 * 1024)
            if not buf:
                break
            h.update(buf)
            done += len(buf)
            on_progress(done, total)
    return h.hexdigest().lower()


def _wipe(*paths: Path) -> None:
    for p in paths:
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass


def download(info: ReleaseInfo, on_progress: Callable[[int, int], None],
             ctl: Control | None = None,
             on_phase: Callable[[str], None] = lambda p: None,
             on_stats: Callable[[dict], None] = lambda s: None) -> Path:
    """Download (resumable, multi-connection) and verify the installer. Returns the Setup (.exe) path.

    Phases reported via on_phase: download -> extract (the SHA-256 verification step).
    on_progress(done, total) refers to the current phase.
    ctl lets the caller pause / resume / cancel. A cancelled or failed download keeps its
    partial file so the next attempt continues from where it stopped.
    """
    ctl = ctl or Control()
    d = update_dir()
    part = d / (info.asset_name + ".part")
    state = Path(str(part) + ".json")
    exe = d / f"BMXQuestPro_Setup_{info.version}.exe"
    try:
        d.mkdir(parents=True, exist_ok=True)
        for old in d.glob("*"):
            if old not in (part, state):
                _wipe(old)
    except OSError as e:
        raise UpdateError("io", str(e)) from e

    key = f"{info.tag}|{info.asset_name}|{info.size}|{info.sha256}"
    headers = {"User-Agent": _HEADERS["User-Agent"]}
    try:
        for attempt in range(2):
            on_phase("download")
            dl = Downloader(info.url, part, key, headers, on_progress, on_stats)
            ctl.attach(dl)
            try:
                dl.run()
            except DownloadError as e:
                raise UpdateError(e.code, str(e)) from e
            if ctl.cancelled:
                raise UpdateError("cancelled")
            size = part.stat().st_size
            if info.size and size != info.size:
                _wipe(part, state)
                if attempt == 0:
                    continue
                raise UpdateError("size", f"{size}/{info.size}")
            if info.sha256:
                on_phase("extract")
                if _sha256_file(part, on_progress, ctl) != info.sha256.lower():
                    _wipe(part, state)
                    if attempt == 0:
                        continue
                    raise UpdateError("hash")
            break
        with open(part, "rb") as f:
            if f.read(2) != b"MZ":
                _wipe(part, state)
                raise UpdateError("pkg", "not an exe")
        os.replace(part, exe)
        _wipe(state)
    except OSError as e:
        exe.unlink(missing_ok=True)
        raise UpdateError("io", str(e)) from e
    except UpdateError:
        exe.unlink(missing_ok=True)
        raise
    return exe


def app_dir() -> Path | None:
    """Install folder of the compiled app (where the database lives). None when running from source."""
    return Path(BASE_DIR) if "__compiled__" in globals() else None


def launch_installer(path: Path) -> None:
    """Run the Setup in the background over the current install folder (CloseApplications closes running copies)."""
    if os.name != "nt":
        subprocess.Popen([str(path)], close_fds=True, cwd=str(path.parent))
        return
    args = [str(path), "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
            "/CLOSEAPPLICATIONS", "/FORCECLOSEAPPLICATIONS"]
    cur = app_dir()
    if cur is not None:
        args.append(f"/DIR={cur}")
    # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP: the Setup keeps running after the app exits
    subprocess.Popen(args, close_fds=True, cwd=str(path.parent), creationflags=0x00000008 | 0x00000200)
