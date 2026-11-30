"""The HD art switch in VERA20K's player profile, VERA.INI: ``[VERA] HdArt=yes|no``.

That's the setting behind Options -> HD art (src/app/persistence/options_profile.rs). VERA.INI lives in
config.toml's ``settings_dir`` (relative to config.toml), which defaults to VERA20K's data folder.

VERA.INI is created by VERA20K itself on its first start, when it imports RA2MD.INI from the game folder.
Creating it before then would skip that import, so ``set_hd_art`` returns False when the file doesn't exist
yet; the launcher remembers the wish and applies it once the game has made the file.
"""
from __future__ import annotations

import re
from pathlib import Path

from . import paths, veraconfig

FILENAME = "VERA.INI"
_SECTION = re.compile(r"^\s*\[([^\]]*)\]")


def settings_dir() -> Path:
    cfg = paths.vera_config()
    text = veraconfig.read(cfg)
    raw = veraconfig.get_paths_key(text, "settings_dir") if text else None
    if not raw:
        return paths.vera_dir()
    p = Path(raw)
    return p if p.is_absolute() else (cfg.parent / p).resolve()


def ini_path() -> Path:
    d = settings_dir()
    try:
        for p in d.iterdir():
            if p.name.lower() == FILENAME.lower() and p.is_file():
                return p
    except OSError:
        pass
    return d / FILENAME


def _parse_bool(v: str) -> bool:
    return v.strip()[:1].lower() in ("y", "t", "1")


def get_hd_art(path: Path | None = None) -> bool | None:
    """True/False from VERA.INI, or None when it doesn't exist yet."""
    path = path or ini_path()
    try:
        text = path.read_bytes().decode("utf-8", "replace")
    except OSError:
        return None
    section, value = "", False
    for line in text.splitlines():
        m = _SECTION.match(line)
        if m:
            section = m.group(1).strip().lower()
        elif section == "vera" and "=" in line and not line.lstrip().startswith(";"):
            k, v = line.split("=", 1)
            if k.strip().lower() == "hdart":
                value = _parse_bool(v)
    return value


def set_ini_key(text: str, section: str, key: str, value: str) -> str:
    nl = "\r\n" if "\r\n" in text else "\n"
    lines = text.splitlines()
    cur, header, found = "", None, None
    for i, line in enumerate(lines):
        m = _SECTION.match(line)
        if m:
            cur = m.group(1).strip().lower()
            if cur == section.lower() and header is None:
                header = i
            continue
        if cur == section.lower() and "=" in line and line.split("=", 1)[0].strip().lower() == key.lower():
            found = i
    new = f"{key}={value}"
    if found is not None:
        lines[found] = new
    elif header is not None:
        lines.insert(header + 1, new)
    else:
        if lines and lines[-1].strip():
            lines.append("")
        lines += [f"[{section}]", new]
    return nl.join(lines) + nl


def set_hd_art(on: bool, path: Path | None = None) -> bool:
    """Write ``[VERA] HdArt=``. Returns False (and writes nothing) if VERA.INI doesn't exist yet."""
    path = path or ini_path()
    try:
        text = path.read_bytes().decode("utf-8", "surrogateescape")
    except OSError:
        return False
    out = set_ini_key(text, "VERA", "HdArt", "yes" if on else "no")
    if out != text:
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_bytes(out.encode("utf-8", "surrogateescape"))
        tmp.replace(path)
    return True
