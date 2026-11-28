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


def _xdg(var: str, default: str) -> Path:
    v = os.environ.get(var)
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
    h = home()
    found += [h / "Emulation/roms", h / "ROMs", h / "roms", h / "RetroPie/roms"]
    out, seen = [], set()
    for p in found:
        rp = str(p)
        if rp not in seen and p.is_dir():
            seen.add(rp)
            out.append(p)
    return out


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
        p = Path(os.path.expanduser(v))
        return p if p.is_absolute() else None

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


def detect_retroarch() -> RetroArchPaths | None:
    h = home()
    cands = [
        (h / ".var/app/org.libretro.RetroArch/config/retroarch", True),
        (_xdg("XDG_CONFIG_HOME", ".config") / "retroarch", False),
        (h / "snap/retroarch/current/.config/retroarch", False),
    ]
    for root, fp in cands:
        if (root / "retroarch.cfg").is_file():
            return RetroArchPaths(root, fp)
    return None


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


def detect_duckstation() -> DuckStationPaths | None:
    """Mirrors DuckStation's own SetDataRoot() order (docs/RESEARCH.md section 3)."""
    h = home()
    cands: list[tuple[Path, str]] = []
    # Portable: settings.ini / portable.txt next to the AppImage (EmuDeck: ~/Applications).
    for d in (h / "Applications", h / "Emulation/tools", h / "emudeck"):
        if (d / "portable.txt").exists() or (d / "settings.ini").exists() and any(d.glob("DuckStation*.AppImage")):
            cands.append((d, "portable"))
    xch = os.environ.get("XDG_CONFIG_HOME")
    if xch and os.path.isabs(xch):
        cands.append((Path(xch) / "duckstation", "native"))
    cands.append((h / ".local/share/duckstation", "appimage"))
    cands.append((h / ".var/app/org.duckstation.DuckStation/config/duckstation", "flatpak"))
    cands.append((h / ".var/app/org.duckstation.DuckStation/data/duckstation", "flatpak"))
    for root, kind in cands:
        if (root / "settings.ini").is_file():
            return DuckStationPaths(root, kind)
    return None
