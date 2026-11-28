"""Self-update for the AppImage from GitHub Releases.

Flow: check the latest release -> if newer, download ``Bezel_Builder-<arch>.AppImage`` next to the
running AppImage, verify its SHA-256 (published as ``<name>.sha256`` by the release workflow),
then atomically swap it in. The running process keeps its old (already mounted) image, so the
swap is safe; the app restarts into the new file. Settings, applied bezels and undo history live
in the home folder and are untouched.

Only works when running as an AppImage ($APPIMAGE). From source, update with git.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import stat
import threading
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import __version__, net

REPO = "divinegigas/bezel-"
API_LATEST = os.environ.get("BEZEL_BUILDER_UPDATE_URL") or f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"


def asset_name(arch: str | None = None) -> str:
    return f"Bezel_Builder-{arch or platform.machine()}.AppImage"


def parse_version(v: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", v.split("-")[0].split("+")[0])
    return tuple(int(n) for n in nums[:4]) or (0,)


def is_newer(remote: str, local: str = __version__) -> bool:
    return parse_version(remote) > parse_version(local)


@dataclass
class Release:
    version: str
    notes: str
    page: str
    url: str           # AppImage download URL
    size: int
    sha256_url: str | None

    @classmethod
    def from_api(cls, d: dict, arch: str | None = None) -> "Release | None":
        want = asset_name(arch)
        assets = {a.get("name"): a for a in d.get("assets", [])}
        a = assets.get(want)
        if not a:
            return None
        sha = assets.get(want + ".sha256")
        return cls(version=d.get("tag_name", "").lstrip("v"), notes=(d.get("body") or "").strip(),
                   page=d.get("html_url") or RELEASES_PAGE, url=a["browser_download_url"],
                   size=int(a.get("size") or 0), sha256_url=sha["browser_download_url"] if sha else None)


def running_appimage() -> Path | None:
    p = os.environ.get("APPIMAGE")
    return Path(p) if p and Path(p).is_file() else None


def check(api_url: str | None = None) -> Release | None:
    """The latest release if it's newer than this build (and has an AppImage for this arch)."""
    api_url = api_url or API_LATEST
    data = json.loads(net.get_bytes(api_url, accept="application/vnd.github+json"))
    if data.get("draft") or data.get("prerelease"):
        return None
    rel = Release.from_api(data)
    if rel and is_newer(rel.version):
        return rel
    return None


class UpdateError(RuntimeError):
    pass


def download_and_install(rel: Release, target: Path | None = None,
                         progress: Callable[[int, int], None] | None = None,
                         cancel: threading.Event | None = None) -> Path:
    """Download the release next to ``target`` (the running AppImage), verify, and swap it in."""
    target = target or running_appimage()
    if target is None:
        raise UpdateError("Not running as an AppImage; update with git instead.")
    if not os.access(target.parent, os.W_OK):
        raise UpdateError(f"Can't write to {target.parent}")
    tmp = target.with_name(f".{target.name}.update-{os.getpid()}")
    expected = None
    if rel.sha256_url:
        expected = net.get_bytes(rel.sha256_url).decode().split()[0].strip().lower()
    h = hashlib.sha256()
    done = 0
    try:
        req = urllib.request.Request(rel.url, headers={"User-Agent": net.USER_AGENT})
        with urllib.request.urlopen(req, timeout=net.TIMEOUT) as resp, open(tmp, "wb") as out:
            total = int(resp.headers.get("Content-Length") or rel.size or 0)
            while True:
                if cancel is not None and cancel.is_set():
                    raise UpdateError("Cancelled")
                chunk = resp.read(1 << 16)
                if not chunk:
                    break
                out.write(chunk)
                h.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total)
        if total and done != total:
            raise UpdateError(f"Download incomplete ({done} of {total} bytes)")
        if expected and h.hexdigest() != expected:
            raise UpdateError("Checksum mismatch; the download was discarded")
        with open(tmp, "rb") as f:
            head = f.read(16)
        if head[:4] != b"\x7fELF":
            raise UpdateError("Downloaded file isn't an AppImage")
        mode = target.stat().st_mode if target.exists() else 0o755
        os.chmod(tmp, mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        os.replace(tmp, target)          # atomic; the running copy stays mounted
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return target
