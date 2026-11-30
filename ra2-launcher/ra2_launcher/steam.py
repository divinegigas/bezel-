"""Find the Steam copy of Red Alert 2 + Yuri's Revenge (app 2229850).

Steam roots (native, ~/.steam symlink, Flatpak, Snap) -> steamapps/libraryfolders.vdf -> each library's
steamapps/appmanifest_2229850.acf -> its ``installdir`` -> steamapps/common/<installdir>.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from . import paths

_TOKEN = re.compile(r'"((?:[^"\\]|\\.)*)"|([{}])|(//[^\n]*)')


def parse_vdf(text: str) -> dict:
    """Parse Valve's text KeyValues format (libraryfolders.vdf, appmanifest_*.acf) into nested dicts.

    Keys are lower-cased; duplicate keys keep the last value. Comments (//) are ignored.
    """
    root: dict = {}
    stack = [root]
    pending: str | None = None
    for m in _TOKEN.finditer(text):
        s, brace, comment = m.groups()
        if comment is not None:
            continue
        if brace == "{":
            child: dict = {}
            stack[-1][(pending or "").lower()] = child
            stack.append(child)
            pending = None
        elif brace == "}":
            if len(stack) > 1:
                stack.pop()
            pending = None
        else:
            s = s.replace('\\"', '"').replace("\\\\", "\\")
            if pending is None:
                pending = s
            else:
                stack[-1][pending.lower()] = s
                pending = None
    return root


def steam_roots(home: Path | None = None) -> list[Path]:
    home = home or paths._home()
    cands = [
        home / ".local/share/Steam",
        home / ".steam/steam",
        home / ".steam/root",
        home / ".var/app/com.valvesoftware.Steam/.local/share/Steam",
        home / "snap/steam/common/.local/share/Steam",
    ]
    out, seen = [], set()
    for c in cands:
        try:
            if not (c / "steamapps").is_dir():
                continue
            real = c.resolve()
        except OSError:
            continue
        if real not in seen:
            seen.add(real)
            out.append(c)
    return out


def library_folders(root: Path) -> list[Path]:
    libs = [root]
    try:
        data = parse_vdf((root / "steamapps/libraryfolders.vdf").read_text(errors="replace"))
    except OSError:
        return libs
    for entry in data.get("libraryfolders", {}).values():
        p = entry.get("path") if isinstance(entry, dict) else entry   # new format: dict; old: plain path
        if isinstance(p, str) and p:
            libs.append(Path(p))
    return libs


@dataclass
class SteamInstall:
    folder: Path
    library: Path
    manifest: Path
    installdir: str


def find_installs(home: Path | None = None, app_id: str = paths.STEAM_APP_ID) -> list[SteamInstall]:
    found: list[SteamInstall] = []
    seen: set[Path] = set()
    for root in steam_roots(home):
        for lib in library_folders(root):
            acf = lib / "steamapps" / f"appmanifest_{app_id}.acf"
            try:
                state = parse_vdf(acf.read_text(errors="replace")).get("appstate", {})
            except OSError:
                continue
            installdir = state.get("installdir") or ""
            if not installdir:
                continue
            folder = lib / "steamapps/common" / installdir
            try:
                real = folder.resolve()
            except OSError:
                continue
            if folder.is_dir() and real not in seen:
                seen.add(real)
                found.append(SteamInstall(folder, lib, acf, installdir))
    return found
