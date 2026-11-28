"""Auto-detection of ROM and emulator locations, plus the app's own directories.

Detection only *reads*. Nothing here writes anywhere except the app's own dirs.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path


def home() -> Path:
    return Path(os.environ.get("HOME") or Path.home())


def in_flatpak_sandbox() -> bool:
    """True when launched inside some Flatpak's sandbox (e.g. Gear Lever's "Launch" button).
    Other apps' ~/.var/app folders are hidden there and XDG dirs point into that sandbox."""
    return os.path.exists("/.flatpak-info")


def _xdg(var: str, default: str) -> Path:
    v = os.environ.get(var)
    if in_flatpak_sandbox():          # XDG_* point into the host app's sandbox: use the real locations
        v = None
    return Path(v) if v and os.path.isabs(v) else home() / default


def data_dir() -> Path:
    return _xdg("XDG_DATA_HOME", ".local/share") / "bezel-builder"


def config_dir() -> Path:
    return _xdg("XDG_CONFIG_HOME", ".config") / "bezel-builder"


def cache_dir() -> Path:
    """Downloaded bezels, indexes, gamedb. Lives in the data dir so offline use survives cache cleaners."""
    return data_dir() / "cache"


# ----------------------------------------------------------------- safety

class UnsafePathError(RuntimeError):
    pass


def ensure_in_home(path: Path) -> Path:
    """Refuse any write outside the user's home directory (Bazzite is immutable; no root ever)."""
    p = Path(os.path.abspath(path))
    h = Path(os.path.abspath(home()))
    if p != h and h not in p.parents:
        raise UnsafePathError(f"refusing to write outside home: {p}")
    return p


# ----------------------------------------------------------------- ROMs

def _emudeck_settings_files() -> list[Path]:
    h = home()
    return [h / ".config/EmuDeck/settings.sh", h / "emudeck/settings.sh"]


def _read_shell_var(path: Path, var: str) -> str | None:
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return None
    m = None
    for m in re.finditer(rf'^\s*(?:export\s+)?{re.escape(var)}=(["\']?)(.*?)\1\s*$', text, re.M):
        pass
    if not m:
        return None
    return m.group(2).replace("$HOME", str(home())).replace("~", str(home()), 1)


def detect_rom_roots() -> list[Path]:
    """Candidate ROM roots, best first. Reads EmuDeck's settings file read-only if present."""
    found: list[Path] = []
    for f in _emudeck_settings_files():
        for var in ("romsPath", "emulationPath"):
            v = _read_shell_var(f, var)
            if v:
                p = Path(v)
                if var == "emulationPath":
                    p = p / "roms"
                found.append(p)
    rd = retrodeck_paths()
    if rd.get("roms_path"):
        found.append(Path(rd["roms_path"]))
    h = home()
    found += [h / "Emulation/roms", h / "retrodeck/roms", h / "ROMs", h / "roms", h / "RetroPie/roms"]
    out, seen = [], set()
    for p in found:
        rp = str(p)
        if rp not in seen and p.is_dir():
            seen.add(rp)
            out.append(p)
    return out


# ----------------------------------------------------------------- Flatpak / RetroDECK

RETRODECK_ID = "net.retrodeck.retrodeck"


def flatpak_app_id(path: Path) -> str | None:
    """``~/.var/app/<id>/...`` -> ``<id>``."""
    parts = Path(path).parts
    if ".var" in parts:
        i = parts.index(".var")
        if len(parts) > i + 2 and parts[i + 1] == "app":
            return parts[i + 2]
    return None


def flatpak_files_dirs(app_id: str) -> list[Path]:
    """Where a Flatpak's /app is on the host (user and system installations)."""
    return [base / "app" / app_id / "current/active/files"
            for base in (home() / ".local/share/flatpak", Path("/var/lib/flatpak"))]


def sandbox_to_host(value: str, app_id: str | None) -> list[Path]:
    """Translate a path as seen inside a Flatpak to host paths (several candidates for /app)."""
    if not app_id:
        return [Path(value)]
    for inside, sub in (("/var/config", "config"), ("/var/data", "data"), ("/var/cache", "cache")):
        if value == inside or value.startswith(inside + "/"):
            return [home() / ".var/app" / app_id / sub / value[len(inside):].lstrip("/")]
    if value == "/app" or value.startswith("/app/"):
        rest = value[len("/app"):].lstrip("/")
        return [d / rest for d in flatpak_files_dirs(app_id)]
    return [Path(value)]


def retrodeck_config_dir() -> Path:
    return home() / ".var/app" / RETRODECK_ID / "config"


def retrodeck_paths() -> dict[str, str]:
    """RetroDECK's own folder settings (retrodeck.json, or the older retrodeck.cfg)."""
    cfg = retrodeck_config_dir() / "retrodeck"
    try:
        import json
        d = json.loads((cfg / "retrodeck.json").read_text())
        return {k: str(v) for k, v in d.get("paths", {}).items()}
    except (OSError, ValueError):
        pass
    out = {}
    try:
        for line in (cfg / "retrodeck.cfg").read_text(errors="replace").splitlines():
            if "=" in line and not line.lstrip().startswith(("#", "[")):
                k, _, v = line.partition("=")
                out[k.strip()] = v.strip().strip('"')
    except OSError:
        pass
    # old key names
    if "rdhome" in out:
        out.setdefault("rd_home_path", out["rdhome"])
    if "roms_folder" in out:
        out.setdefault("roms_path", out["roms_folder"])
    return out


def _same(a: Path | str, b: Path | str) -> bool:
    try:
        return os.path.realpath(a) == os.path.realpath(b)
    except OSError:
        return False


def rom_root_is_retrodeck(rom_root: Path | None) -> bool:
    """The ROM folder belongs to RetroDECK: its config says so, or the folder around it looks like it."""
    if rom_root is None:
        return False
    rd = retrodeck_paths()
    if rd.get("roms_path") and _same(rd["roms_path"], rom_root):
        return True
    if rd.get("rd_home_path") and _same(rd["rd_home_path"], rom_root.parent):
        return True
    parent = rom_root.parent
    return parent.name.lower() == "retrodeck" or (parent / "ES-DE").is_dir() and (parent / "bios").is_dir()


# ----------------------------------------------------------------- RetroArch

@dataclass
class RetroArchPaths:
    root: Path           # .../retroarch
    flatpak: bool

    @property
    def config_file(self) -> Path:
        return self.root / "retroarch.cfg"

    @property
    def overrides_dir(self) -> Path:
        return self.root / "config"

    def _cfg_path(self, key: str) -> Path | None:
        """A directory setting from retroarch.cfg (``~`` expanded; RetroArch's ``:`` = app dir is ignored)."""
        v = read_cfg_value(self.config_file, key)
        if not v or v in ("default", ":") or v.startswith(":"):
            return None
        v = os.path.expanduser(v)
        if not os.path.isabs(v):
            return None
        cands = sandbox_to_host(v, flatpak_app_id(self.root)) if self.flatpak else [Path(v)]
        for c in cands:
            if c.exists():
                return c
        return cands[0]

    @property
    def cores_dir(self) -> Path:
        return self._cfg_path("libretro_directory") or self.root / "cores"

    @property
    def info_dir(self) -> Path:
        return self._cfg_path("libretro_info_path") or self.root / "info"

    @property
    def core_dirs(self) -> list[Path]:
        """Every place this RetroArch may load cores from (configured one first)."""
        out = [self.cores_dir, self.root / "cores"]
        if self.flatpak:
            # cores bundled/installed by the Flatpak itself (user and system installations)
            for base in (home() / ".local/share/flatpak", Path("/var/lib/flatpak")):
                out.append(base / "app/org.libretro.RetroArch/current/active/files/lib/libretro")
        seen, uniq = set(), []
        for d in out:
            if str(d) not in seen:
                seen.add(str(d))
                uniq.append(d)
        return uniq

    @property
    def overlays_dir(self) -> Path:
        # EmuDeck's flatpak config uses "overlays"; stock RetroArch uses "overlay".
        for n in ("overlays", "overlay"):
            if (self.root / n).is_dir():
                return self.root / n
        return self.root / "overlays"


RA_FLATPAK = ".var/app/org.libretro.RetroArch/config/retroarch"


def _ra_from_root(root: Path) -> RetroArchPaths:
    return RetroArchPaths(root, ".var/app/" in str(root))


def _emudeck_link_parents(rom_root: Path | None, emu: str) -> list[Path]:
    """EmuDeck (classic layout) links Emulation/saves/<emu>/{saves,states} to folders inside the
    emulator's own data directory; resolving them reveals where that directory is."""
    out = []
    roots = [rom_root.parent] if rom_root else []
    roots += [home() / "Emulation"]
    for em in roots:
        for sub in ("saves", "states"):
            link = em / "saves" / emu / sub
            try:
                if link.is_symlink():
                    target = Path(os.path.realpath(link))
                    out.append(target.parent)
            except OSError:
                pass
    return out


def _search(names: tuple[str, ...], check, max_depth: int = 5, budget: int = 40000) -> list[Path]:
    """Bounded search of likely places under home for a config file; newest first."""
    h = home()
    starts = [h / ".var/app", h / ".config", h / ".local/share", h / "Applications", h / "Emulation",
              h / ".steam/steam/steamapps/common", h / ".local/share/Steam/steamapps/common", h / "snap"]
    skip = {"roms", "media", "downloaded_media", "cache", "Cache", "shaders", "thumbnails", "overlays",
            "overlay", "playlists", "assets", "database", "saves", "states", "screenshots", "bios",
            "texturepacks", "storage", "node_modules", ".git", "Trash", "baloo", "flatpak"}
    found: list[Path] = []
    seen = 0
    stack = [(d, 0) for d in starts if d.is_dir()]
    while stack and seen < budget:
        d, depth = stack.pop()
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        seen += len(entries)
        for e in entries:
            try:
                if e.is_file(follow_symlinks=True) and e.name in names and check(Path(e.path)):
                    found.append(Path(e.path).parent)
                elif e.is_dir(follow_symlinks=False) and depth < max_depth and e.name not in skip:
                    stack.append((Path(e.path), depth + 1))
            except OSError:
                continue
    found.sort(key=lambda p: max((p / n).stat().st_mtime for n in names if (p / n).exists()), reverse=True)
    return list(dict.fromkeys(found))


def _is_ra_cfg(p: Path) -> bool:
    try:
        head = p.read_text(errors="replace")[:200000]
    except OSError:
        return False
    return "libretro_directory" in head or "video_driver" in head or "input_overlay" in head


def find_retroarch_all(rom_root: Path | None = None) -> list[RetroArchPaths]:
    """Every RetroArch config folder we can find, best guess first."""
    h = home()
    cands: list[Path] = []
    rd_ra = retrodeck_config_dir() / "retroarch"
    # 1. the installation the ROM folder belongs to (RetroDECK, or EmuDeck's save links)
    if rom_root_is_retrodeck(rom_root) and (rd_ra / "retroarch.cfg").is_file():
        cands.append(rd_ra)
    cands += [p for p in _emudeck_link_parents(rom_root, "retroarch") if (p / "retroarch.cfg").is_file()]
    # 2. standard locations
    for root in (h / RA_FLATPAK, rd_ra, _xdg("XDG_CONFIG_HOME", ".config") / "retroarch", h / ".config/retroarch",
                 h / "snap/retroarch/current/.config/retroarch"):
        if (root / "retroarch.cfg").is_file():
            cands.append(root)
    cands += _search(("retroarch.cfg",), _is_ra_cfg)
    # installed but never configured: the Flatpak's folder exists without a retroarch.cfg yet
    if not cands and (h / ".var/app/org.libretro.RetroArch").is_dir():
        cands.append(h / RA_FLATPAK)
    out, seen = [], set()
    for c in cands:
        k = os.path.realpath(c)
        if k not in seen:
            seen.add(k)
            out.append(_ra_from_root(c))
    return out


def detect_retroarch(rom_root: Path | None = None) -> RetroArchPaths | None:
    found = find_retroarch_all(rom_root)
    return found[0] if found else None


# ----------------------------------------------------------------- DuckStation

@dataclass
class DuckStationPaths:
    root: Path           # DataRoot
    kind: str            # "appimage" | "flatpak" | "portable" | "native"

    @property
    def settings_file(self) -> Path:
        return self.root / "settings.ini"

    @property
    def gamesettings_dir(self) -> Path:
        """Honours ``[Folders] GameSettings`` (relative to DataRoot or absolute)."""
        val = read_ini_value(self.settings_file, "Folders", "GameSettings")
        if val:
            p = Path(val)
            return p if p.is_absolute() else self.root / p
        return self.root / "gamesettings"

    @property
    def cache_dir(self) -> Path:
        val = read_ini_value(self.settings_file, "Folders", "Cache")
        if val:
            p = Path(val)
            return p if p.is_absolute() else self.root / p
        return self.root / "cache"

    @property
    def can_read_home(self) -> bool:
        """Flatpak DuckStation may not see files outside its sandbox."""
        return self.kind != "flatpak"


def read_cfg_value(path: Path, key: str) -> str | None:
    """A value from a RetroArch-style ``key = "value"`` file."""
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return None
    m = None
    for m in re.finditer(rf'^\s*{re.escape(key)}\s*=\s*"?([^"\n]*)"?\s*$', text, re.M):
        pass
    return m.group(1).strip() if m else None


def read_ini_value(path: Path, section: str, key: str) -> str | None:
    try:
        lines = path.read_text(errors="replace").splitlines()
    except OSError:
        return None
    cur = None
    for line in lines:
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            cur = s[1:-1].strip()
        elif cur == section and "=" in s and not s.startswith(("#", ";")):
            k, _, v = s.partition("=")
            if k.strip() == key:
                return v.strip()
    return None


def _is_ds_settings(p: Path) -> bool:
    try:
        text = p.read_text(errors="replace")[:400000]
    except OSError:
        return False
    return "[Main]" in text and any(sec in text for sec in ("[Console]", "[BIOS]", "[GPU]", "[MemoryCards]"))


def _ds_kind(root: Path) -> str:
    r = str(root)
    if RETRODECK_ID in r:
        return "retrodeck"
    if "org.duckstation.DuckStation" in r:
        return "flatpak"
    if r.endswith(".local/share/duckstation"):
        return "appimage"
    return "portable" if (root / "portable.txt").exists() else "native"


def find_duckstation_all(rom_root: Path | None = None) -> list[DuckStationPaths]:
    """Mirrors DuckStation's own SetDataRoot() order (docs/RESEARCH.md section 3), then searches."""
    h = home()
    cands: list[Path] = []
    rd_ds = retrodeck_config_dir() / "duckstation"
    if rom_root_is_retrodeck(rom_root) and (rd_ds / "settings.ini").is_file():
        cands.append(rd_ds)
    cands += [p for p in _emudeck_link_parents(rom_root, "duckstation") if (p / "settings.ini").is_file()]
    for d in (h / "Applications", h / "Emulation/tools", h / "emudeck"):
        if (d / "portable.txt").exists() or ((d / "settings.ini").exists() and any(d.glob("[Dd]uck[Ss]tation*"))):
            cands.append(d)
    xch = None if in_flatpak_sandbox() else os.environ.get("XDG_CONFIG_HOME")
    if xch and os.path.isabs(xch):
        cands.append(Path(xch) / "duckstation")
    cands += [h / ".local/share/duckstation", rd_ds, h / ".config/duckstation",
              h / ".var/app/org.duckstation.DuckStation/config/duckstation",
              h / ".var/app/org.duckstation.DuckStation/data/duckstation"]
    cands = [c for c in cands if (c / "settings.ini").is_file()]
    cands += _search(("settings.ini",), _is_ds_settings)
    if not cands:   # installed, never configured
        for c in (h / ".local/share/duckstation", h / ".var/app/org.duckstation.DuckStation/config/duckstation"):
            if c.is_dir():
                cands.append(c)
    out, seen = [], set()
    for c in cands:
        k = os.path.realpath(c)
        if k not in seen:
            seen.add(k)
            out.append(DuckStationPaths(c, _ds_kind(c)))
    return out


def detect_duckstation(rom_root: Path | None = None) -> DuckStationPaths | None:
    found = find_duckstation_all(rom_root)
    return found[0] if found else None
