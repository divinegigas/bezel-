"""Scan a ROM root into systems and games. Read-only: ROM files are never touched."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .systems import IGNORED_EXTENSIONS, SYSTEMS, System, system_for_folder

SKIP_DIRS = {"media", "images", "videos", "manuals", "downloaded_media", "screenshots", "bios",
             "covers", "marquees", "snaps", "boxart", "titles", "bezels", "overlays", "saves", "states"}
MAX_DEPTH = 4
DISC_RE = re.compile(r"\s*[\(\[]\s*(?:disc|disk|cd)\s*([0-9]+|[a-z])(?:\s*of\s*\d+)?\s*[\)\]]", re.I)


@dataclass
class Game:
    system: System
    path: Path                         # the file a frontend launches (m3u, chd, zip, ...)
    rom_root: Path
    discs: list[Path] = field(default_factory=list)   # all disc files (multi-disc), incl. path's
    serial: str | None = None          # PS1 serial once identified
    serial_source: str = ""

    @property
    def title(self) -> str:
        """Name used for matching: the launched file's stem (disc 1 for grouped discs)."""
        return self.path.stem

    @property
    def display_title(self) -> str:
        return DISC_RE.sub("", self.title).strip() if len(self.discs) > 1 else self.title

    @property
    def key(self) -> str:
        try:
            rel = self.path.relative_to(self.rom_root)
        except ValueError:
            return self.path.as_posix()
        return rel.as_posix()

    @property
    def launch_stems(self) -> list[str]:
        """Every file stem RetroArch might be launched with for this game (override names)."""
        stems = [self.path.stem]
        for d in self.discs:
            if d.stem not in stems:
                stems.append(d.stem)
        return stems

    @property
    def is_multidisc(self) -> bool:
        return len(self.discs) > 1


@dataclass
class SystemScan:
    system: System
    folder: Path
    games: list[Game]


def _referenced_files(f: Path) -> list[Path]:
    """Files referenced by an m3u / cue / gdi (resolved relative to it)."""
    ext = f.suffix.lower()
    try:
        text = f.read_text(errors="replace")
    except OSError:
        return []
    out: list[Path] = []
    if ext == ".m3u":
        for line in text.splitlines():
            s = line.strip()
            if s and not s.startswith("#"):
                out.append((f.parent / s.split("|", 1)[0]).resolve())
    elif ext == ".cue":
        for m in re.finditer(r'^\s*FILE\s+(?:"([^"]+)"|(\S+))', text, re.M | re.I):
            out.append((f.parent / (m.group(1) or m.group(2))).resolve())
    elif ext == ".gdi":
        for line in text.splitlines()[1:]:
            m = re.match(r'\s*\d+\s+\d+\s+\d+\s+\d+\s+(?:"([^"]+)"|(\S+))', line)
            if m:
                out.append((f.parent / (m.group(1) or m.group(2))).resolve())
    return out


def _walk(folder: Path, depth: int = 0):
    try:
        entries = sorted(os.scandir(folder), key=lambda e: e.name.lower())
    except OSError:
        return
    for e in entries:
        p = Path(e.path)
        try:
            is_dir = e.is_dir()  # follows symlinks (EmuDeck links roms to SD cards)
        except OSError:
            continue
        if is_dir:
            if depth < MAX_DEPTH and e.name.lower() not in SKIP_DIRS:
                yield from _walk(p, depth + 1)
        else:
            yield p


def scan_system(system: System, folder: Path, rom_root: Path) -> SystemScan:
    # A system's own extensions win over the generic ignore list (.md is Mega Drive, not Markdown).
    files = [f for f in _walk(folder)
             if f.suffix.lower() in system.extensions and not f.name.startswith("._")
             and (f.suffix.lower() not in IGNORED_EXTENSIONS or f.suffix.lower() in system.extensions)
             and f.name.lower() not in ("readme.md", "systeminfo.txt", "metadata.txt")]

    # Files referenced by playlists / cue sheets are parts of another game.
    consumed: set[Path] = set()
    m3u_discs: dict[Path, list[Path]] = {}
    for f in files:
        ext = f.suffix.lower()
        if ext in (".m3u", ".cue", ".gdi"):
            refs = _referenced_files(f)
            if ext == ".m3u":
                m3u_discs[f] = refs
                consumed.update(refs)
                # Also the bins behind the m3u's cue files
                for r in refs:
                    if r.suffix.lower() == ".cue" and r.is_file():
                        consumed.update(_referenced_files(r))
            else:
                consumed.update(refs)

    games: list[Game] = []
    loose: list[Path] = []
    stems_with_primary = {f.with_suffix("").as_posix().lower() for f in files
                          if f.suffix.lower() not in system.secondary}
    for f in files:
        rf = f.resolve()
        if rf in consumed:
            continue
        ext = f.suffix.lower()
        if ext in system.secondary and f.with_suffix("").as_posix().lower() in stems_with_primary:
            continue
        if ext == ".m3u":
            discs = [d for d in m3u_discs.get(f, []) if d.exists()] or m3u_discs.get(f, [])
            games.append(Game(system, f, rom_root, discs=discs))
        else:
            loose.append(f)

    # Group loose "(Disc N)" files of the same game in the same folder.
    groups: dict[tuple[Path, str], list[Path]] = {}
    for f in loose:
        if DISC_RE.search(f.stem):
            groups.setdefault((f.parent, DISC_RE.sub("", f.stem).strip().lower()), []).append(f)
        else:
            games.append(Game(system, f, rom_root, discs=[f]))
    for (_, _), members in groups.items():
        members.sort(key=_disc_number)
        games.append(Game(system, members[0], rom_root, discs=members))

    games.sort(key=lambda g: g.title.lower())
    return SystemScan(system, folder, games)


def _disc_number(p: Path) -> tuple[int, str]:
    m = DISC_RE.search(p.stem)
    if not m:
        return (0, p.stem)
    v = m.group(1)
    return (int(v) if v.isdigit() else ord(v.lower()) - 96, p.stem)


def detect_systems(rom_root: Path) -> list[tuple[System, Path]]:
    """Known system folders under the ROM root (first folder wins per system)."""
    out: dict[str, tuple[System, Path]] = {}
    try:
        children = sorted(p for p in rom_root.iterdir() if p.is_dir())
    except OSError:
        return []
    for child in children:
        sysdef = system_for_folder(child.name)
        if sysdef and sysdef.key not in out:
            out[sysdef.key] = (sysdef, child)
        elif sysdef:
            # Several folders for one system (e.g. genesis + megadrive): keep both by suffixing.
            out[f"{sysdef.key}:{child.name}"] = (sysdef, child)
    order = {s.key: i for i, s in enumerate(SYSTEMS)}
    return sorted(out.values(), key=lambda t: (order.get(t[0].key, 999), t[1].name))


def scan(rom_root: Path, disabled: set[str] | None = None) -> list[SystemScan]:
    disabled = disabled or set()
    out = []
    for sysdef, folder in detect_systems(rom_root):
        if sysdef.key in disabled:
            continue
        res = scan_system(sysdef, folder, rom_root)
        if res.games:
            out.append(res)
    return out
