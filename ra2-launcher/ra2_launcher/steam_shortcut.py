"""Add the launcher to Steam as a non-Steam game, with library artwork.

Steam keeps non-Steam games in ``userdata/<account>/config/shortcuts.vdf`` (binary KeyValues) and custom
artwork in ``userdata/<account>/config/grid/``, named after the shortcut's app id:

    <id>p.png       portrait capsule, 600x900        <id>_hero.png   library hero, 1920x620
    <id>.png        wide capsule, 920x430            <id>_logo.png   logo drawn over the hero
    <id>_icon.png   icon (also set in the shortcut)

Steam reads shortcuts.vdf at start and rewrites it at exit, so it must be closed while we write.
Everything here is local file editing; no network.
"""
from __future__ import annotations

import os
import shutil
import struct
import sys
import zlib
from dataclasses import dataclass
from pathlib import Path

from . import paths, steam

DEFAULT_NAME = "Red Alert 2 Remaster Project"
TAG = "RA2 Launcher"                      # marks our entry, so a second press updates it instead of duplicating
STEAMID64_BASE = 76561197960265728
ART_KINDS = ("portrait", "wide", "hero", "logo", "icon")


# --- binary KeyValues (shortcuts.vdf) -------------------------------------------------------------

_MAP, _STR, _INT, _END = b"\x00", b"\x01", b"\x02", b"\x08"


def parse_binary_vdf(data: bytes) -> dict:
    pos = 0

    def cstr() -> str:
        nonlocal pos
        end = data.index(b"\x00", pos)
        s = data[pos:end].decode("utf-8", "surrogateescape")
        pos = end + 1
        return s

    def mapping() -> dict:
        nonlocal pos
        out: dict = {}
        while pos < len(data):
            t = data[pos:pos + 1]
            pos += 1
            if t == _END:
                return out
            key = cstr()
            if t == _MAP:
                out[key] = mapping()
            elif t == _STR:
                out[key] = cstr()
            elif t == _INT:
                out[key] = struct.unpack_from("<i", data, pos)[0]
                pos += 4
            elif t == b"\x07":                          # uint64
                out[key] = struct.unpack_from("<Q", data, pos)[0]
                pos += 8
            elif t == b"\x03":                          # float
                out[key] = struct.unpack_from("<f", data, pos)[0]
                pos += 4
            else:
                raise ValueError(f"unknown binary VDF type {t!r} at {pos - 1}")
        return out

    return mapping()


def dump_binary_vdf(obj: dict) -> bytes:
    out = bytearray()

    def mapping(m: dict) -> None:
        for k, v in m.items():
            key = str(k).encode("utf-8", "surrogateescape") + b"\x00"
            if isinstance(v, dict):
                out.extend(_MAP + key)
                mapping(v)
                out.extend(_END)
            elif isinstance(v, bool) or isinstance(v, int):
                out.extend(_INT + key + struct.pack("<i", int(v)))
            else:
                out.extend(_STR + key + str(v).encode("utf-8", "surrogateescape") + b"\x00")

    mapping(obj)
    out.extend(_END)
    return bytes(out)


# --- where ----------------------------------------------------------------------------------------

@dataclass
class SteamUser:
    root: Path              # Steam root
    account_id: str         # the userdata/<id> folder name
    persona: str = ""

    @property
    def config(self) -> Path:
        return self.root / "userdata" / self.account_id / "config"

    @property
    def shortcuts(self) -> Path:
        return self.config / "shortcuts.vdf"

    @property
    def grid(self) -> Path:
        return self.config / "grid"

    @property
    def flatpak(self) -> bool:
        return "com.valvesoftware.Steam" in str(self.root)


def find_users(home: Path | None = None) -> list[SteamUser]:
    """Steam accounts that have logged in on this machine; the most recent login first."""
    users: list[SteamUser] = []
    for root in steam.steam_roots(home):
        ud = root / "userdata"
        if not ud.is_dir():
            continue
        ids = [p.name for p in ud.iterdir() if p.is_dir() and p.name.isdigit() and p.name != "0"]
        recent, names = None, {}
        try:
            login = steam.parse_vdf((root / "config/loginusers.vdf").read_text(errors="replace"))
            for sid, info in login.get("users", {}).items():
                if not sid.isdigit() or not isinstance(info, dict):
                    continue
                acc = str(int(sid) - STEAMID64_BASE)
                names[acc] = info.get("personaname", "")
                if info.get("mostrecent") == "1":
                    recent = acc
        except OSError:
            pass
        ids.sort(key=lambda a: (a != recent, a))
        users += [SteamUser(root, a, names.get(a, "")) for a in ids]
    return users


def steam_running() -> bool:
    """Is a Steam client running (native or Flatpak)?"""
    try:
        procs = [p for p in Path("/proc").iterdir() if p.name.isdigit()]
    except OSError:
        return False
    for p in procs:
        try:
            comm = (p / "comm").read_text().strip()
        except OSError:
            continue
        if comm in ("steam", "steamwebhelper"):
            return True
    return False


# --- the shortcut ---------------------------------------------------------------------------------

def launch_target() -> tuple[str, str, str]:
    """(exe, start dir, launch options) that start the game with the last chosen mod."""
    image = os.environ.get("APPIMAGE")
    if image and Path(image).is_file():
        exe = Path(image)
        return f'"{exe}"', f'"{exe.parent}"', "play --or-gui"
    # Running from source: python -m ra2_launcher
    pkg_root = Path(__file__).resolve().parent.parent
    return f'"{sys.executable}"', f'"{pkg_root}"', "-m ra2_launcher play --or-gui"


def shortcut_id(exe: str, name: str) -> int:
    """Steam's id for a non-Steam game: CRC32 of exe + name with the top bit set (unsigned)."""
    return (zlib.crc32((exe + name).encode("utf-8")) & 0xFFFFFFFF) | 0x80000000


def _signed(n: int) -> int:
    return n - (1 << 32) if n >= 1 << 31 else n


def _is_ours(entry: dict) -> bool:
    tags = entry.get("tags") or {}
    return TAG in (tags.values() if isinstance(tags, dict) else []) or \
        "ra2_launcher" in entry.get("LaunchOptions", "") or "RA2_Launcher" in entry.get("Exe", "")


@dataclass
class Result:
    user: SteamUser
    app_id: int             # unsigned, as used for grid file names
    name: str
    updated: bool           # True if an existing entry was updated
    art: dict[str, Path]
    backup: Path | None


def add_to_steam(user: SteamUser, name: str, art: dict[str, bytes]) -> Result:
    """Create or update our shortcut for ``user`` and write the artwork (PNG bytes per ART_KINDS key)."""
    exe, start_dir, options = launch_target()
    try:
        data = parse_binary_vdf(user.shortcuts.read_bytes())
    except FileNotFoundError:
        data = {}
    shortcuts = data.get("shortcuts")
    if not isinstance(shortcuts, dict):
        shortcuts = {}
    entries = list(shortcuts.values())
    existing = next((e for e in entries if isinstance(e, dict) and _is_ours(e)), None)
    updated = existing is not None
    if existing is not None and existing.get("appid"):
        app_id = existing["appid"] & 0xFFFFFFFF   # keep the id: play time, collections and art stay attached
    else:
        app_id = shortcut_id(exe, name)
    user.grid.mkdir(parents=True, exist_ok=True)
    files = {"portrait": f"{app_id}p.png", "wide": f"{app_id}.png", "hero": f"{app_id}_hero.png",
             "logo": f"{app_id}_logo.png", "icon": f"{app_id}_icon.png"}
    written: dict[str, Path] = {}
    for kind, blob in art.items():
        if kind in files and blob:
            dest = user.grid / files[kind]
            tmp = dest.with_name(dest.name + ".tmp")
            tmp.write_bytes(blob)
            tmp.replace(dest)
            written[kind] = dest
    entry = existing if existing is not None else {}
    entry.update({
        "appid": _signed(app_id),
        "AppName": name,
        "Exe": exe,
        "StartDir": start_dir,
        "icon": str(written.get("icon", entry.get("icon", ""))),
        "ShortcutPath": "",
        "LaunchOptions": options,
        "IsHidden": 0,
        "AllowDesktopConfig": 1,
        "AllowOverlay": 1,
        "OpenVR": 0,
        "Devkit": 0,
        "DevkitGameID": "",
        "DevkitOverrideAppID": 0,
        "LastPlayTime": entry.get("LastPlayTime", 0),
        "FlatpakAppID": "",
    })
    tags = entry.get("tags") if isinstance(entry.get("tags"), dict) else {}
    if TAG not in tags.values():
        tags[str(len(tags))] = TAG
    entry["tags"] = tags
    if existing is None:
        entries.append(entry)
    data = {"shortcuts": {str(i): e for i, e in enumerate(entries)}}
    backup = None
    user.config.mkdir(parents=True, exist_ok=True)
    if user.shortcuts.exists():
        backup = user.shortcuts.with_name("shortcuts.vdf.bak")
        shutil.copy2(user.shortcuts, backup)
    tmp = user.shortcuts.with_name("shortcuts.vdf.tmp")
    tmp.write_bytes(dump_binary_vdf(data))
    tmp.replace(user.shortcuts)
    return Result(user, app_id, name, updated, written, backup)


# --- artwork from Steam's own cache ---------------------------------------------------------------

_CACHE_NAMES = {
    "portrait": ("library_600x900_2x", "library_600x900", "library_capsule"),
    "wide": ("header", "library_header", "capsule_616x353"),
    "hero": ("library_hero_2x", "library_hero"),
    "logo": ("logo_2x", "logo"),
}


def cached_art(app_id: str = paths.STEAM_APP_ID, home: Path | None = None) -> dict[str, Path]:
    """Artwork Steam has already downloaded for a game you own (appcache/librarycache), by kind.

    Handles both layouts: ``librarycache/<appid>_library_600x900.jpg`` (older clients) and
    ``librarycache/<appid>/[<hash>/]library_600x900.jpg`` (2024+ clients).
    """
    found: dict[str, Path] = {}
    for root in steam.steam_roots(home):
        cache = root / "appcache/librarycache"
        if not cache.is_dir():
            continue
        candidates: list[Path] = []
        sub = cache / app_id
        if sub.is_dir():
            candidates += [p for p in sub.rglob("*") if p.is_file()]
        candidates += [p for p in cache.glob(f"{app_id}_*") if p.is_file()]
        for kind, names in _CACHE_NAMES.items():
            if kind in found:
                continue
            for n in names:
                hit = next((p for p in candidates if p.stem in (n, f"{app_id}_{n}")
                            and p.suffix.lower() in (".jpg", ".png")), None)
                if hit:
                    found[kind] = hit
                    break
    return found
