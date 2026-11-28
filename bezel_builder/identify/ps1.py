"""PS1 disc serial identification (same algorithm as DuckStation's GetGameDetailsFromImage).

Order: DuckStation game list cache -> disc header (cue/bin, iso, chd, pbp, m3u) ->
filename lookup in DuckStation's gamedb (``saveName``).
"""
from __future__ import annotations

import re
import struct
from pathlib import Path

from . import chd as chdmod
from .iso9660 import FileSectorReader, read_file

_BOOT = re.compile(rb"^\s*BOOT\s*=\s*(\S+)", re.I | re.M)
_SERIAL_SHAPE = re.compile(r"^[A-Z]{4}-\d{5}$")


def normalize_exe(exe: str) -> str:
    """``cdrom:\\SLUS_007.00;1`` -> ``SLUS-00700`` (DuckStation's exact transform)."""
    s = exe.replace("/", "\\")
    s = s.split("\\")[-1]
    s = s.split(":")[-1]
    s = s.split(";")[0]
    s = s.replace(".", "").replace("_", "-").upper()
    return s


def normalize_disc_id(disc_id: str) -> str:
    """``SLUS00700`` -> ``SLUS-00700`` (PBP DISC_ID)."""
    d = disc_id.strip().upper().replace("_", "-")
    if "-" not in d and len(d) >= 9 and d[:4].isalpha():
        d = d[:4] + "-" + d[4:]
    return d


def serial_from_system_cnf(data: bytes) -> str | None:
    m = _BOOT.search(data)
    if not m:
        return None
    return normalize_exe(m.group(1).decode("ascii", "replace"))


# --------------------------------------------------------------- per format

def _cue_data_track(cue: Path) -> tuple[Path, int, int] | None:
    """(file, sector_size, data_offset) for the first data track of a cue sheet."""
    try:
        text = cue.read_text(errors="replace")
    except OSError:
        return None
    cur_file = None
    for line in text.splitlines():
        m = re.match(r'\s*FILE\s+(?:"([^"]+)"|(\S+))', line, re.I)
        if m:
            cur_file = cue.parent / (m.group(1) or m.group(2))
            continue
        m = re.match(r"\s*TRACK\s+\d+\s+(\S+)", line, re.I)
        if m and cur_file is not None:
            mode = m.group(1).upper()
            if mode == "AUDIO":
                continue
            if mode in ("MODE1/2048", "MODE2/2048"):
                return cur_file, 2048, 0
            if mode == "MODE1/2352":
                return cur_file, 2352, 16
            if mode == "MODE2/2352":
                return cur_file, 2352, 24
            if mode == "MODE2/2336":
                return cur_file, 2336, 8
            return cur_file, 2352, 24
    return None


def serial_from_cue(cue: Path) -> str | None:
    t = _cue_data_track(cue)
    if not t or not t[0].is_file():
        return None
    with FileSectorReader(t[0], t[1], t[2]) as r:
        cnf = read_file(r, "SYSTEM.CNF")
    return serial_from_system_cnf(cnf) if cnf else None


def serial_from_image(path: Path) -> str | None:
    with FileSectorReader(path) as r:
        cnf = read_file(r, "SYSTEM.CNF")
    return serial_from_system_cnf(cnf) if cnf else None


def serial_from_chd(path: Path) -> str | None:
    if not chdmod.available():
        return None
    with chdmod.ChdSectorReader(path) as r:
        cnf = read_file(r, "SYSTEM.CNF")
    return serial_from_system_cnf(cnf) if cnf else None


def serial_from_pbp(path: Path) -> str | None:
    """PSP eboot: PARAM.SFO (offset in the PBP header) key DISC_ID."""
    with open(path, "rb") as fh:
        head = fh.read(40)
        if head[:4] != b"\x00PBP":
            return None
        offsets = struct.unpack_from("<8I", head, 8)
        fh.seek(offsets[0])
        sfo = fh.read(max(0, offsets[1] - offsets[0]) or 4096)
    if sfo[:4] != b"\x00PSF":
        return None
    key_start, data_start, count = struct.unpack_from("<III", sfo, 8)
    for i in range(count):
        koff, _fmt, dlen, _dmax, doff = struct.unpack_from("<HHIII", sfo, 20 + i * 16)
        key = sfo[key_start + koff:sfo.index(b"\0", key_start + koff)].decode("ascii", "replace")
        if key == "DISC_ID":
            val = sfo[data_start + doff:data_start + doff + dlen].split(b"\0")[0].decode("ascii", "replace")
            return normalize_disc_id(val)
    return None


def _m3u_first(path: Path) -> Path | None:
    try:
        for line in path.read_text(errors="replace").splitlines():
            s = line.strip()
            if s and not s.startswith("#"):
                return path.parent / s
    except OSError:
        pass
    return None


def serial_from_file(path: Path, depth: int = 0) -> str | None:
    ext = path.suffix.lower()
    try:
        if ext == ".m3u" and depth < 2:
            first = _m3u_first(path)
            return serial_from_file(first, depth + 1) if first and first.exists() else None
        if ext == ".cue":
            return serial_from_cue(path)
        if ext == ".chd":
            return serial_from_chd(path)
        if ext == ".pbp":
            return serial_from_pbp(path)
        if ext in (".iso", ".bin", ".img"):
            return serial_from_image(path)
    except (OSError, EOFError, ValueError, struct.error, chdmod.ChdError):
        return None
    return None


def looks_like_serial(s: str | None) -> bool:
    return bool(s and _SERIAL_SHAPE.match(s))


def identify(path: Path, cache: dict[str, str] | None = None, gamedb=None) -> tuple[str | None, str]:
    """Return (serial, how) for a PS1 game file. ``how`` is one of cache/header/filename/''."""
    if cache:
        for key in (str(path), str(path.resolve())):
            if key in cache:
                return cache[key], "duckstation-cache"
    s = serial_from_file(path)
    if s:
        return (gamedb.canonical(s) if gamedb else s), "disc-header"
    if gamedb is not None:
        s = gamedb.serial_for_title(path.stem)
        if not s and path.suffix.lower() == ".m3u":
            first = _m3u_first(path)
            if first:
                s = gamedb.serial_for_title(first.stem)
        if s:
            return s, "filename"
    return None, ""
