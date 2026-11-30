"""Read and edit VERA20K's config.toml without disturbing anything else in it.

VERA20K parses config.toml with its own line-based reader (src/util/config.rs), so this edits single
lines the same way its own ``set_paths_key`` does, instead of round-tripping through a TOML library:
comments, ordering and every other section stay byte-for-byte the same.
"""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from . import paths

_SECTION = re.compile(r"^\s*\[\s*([^\]]+?)\s*\]")


def _quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _unquote(raw: str) -> str | None:
    raw = raw.strip()
    if raw.startswith("'"):
        end = raw.find("'", 1)
        return raw[1:end] if end > 0 else None
    if not raw.startswith('"'):
        return None
    out, i = [], 1
    esc = {'"': '"', "\\": "\\", "n": "\n", "t": "\t", "r": "\r"}
    while i < len(raw):
        c = raw[i]
        if c == '"':
            return "".join(out)
        if c == "\\" and i + 1 < len(raw):
            out.append(esc.get(raw[i + 1], raw[i + 1]))
            i += 2
            continue
        out.append(c)
        i += 1
    return None


def get_paths_key(contents: str, key: str) -> str | None:
    section = ""
    for line in contents.lstrip("﻿").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        m = _SECTION.match(s)
        if m:
            section = m.group(1)
            continue
        if section == "paths" and "=" in s:
            k, v = s.split("=", 1)
            if k.strip() == key:
                return _unquote(v)
    return None


def set_paths_key(contents: str, key: str, value: str) -> str:
    """Set ``[paths] key = "value"``: replace the line, else fill in a commented example, else add it."""
    contents = contents.lstrip("﻿")
    nl = "\r\n" if "\r\n" in contents else "\n"
    lines = contents.splitlines()
    new = f"{key} = {_quote(value)}"
    header = assigned = example = None
    section = ""
    for i, line in enumerate(lines):
        s = line.strip()
        m = _SECTION.match(s)
        if m:
            section = m.group(1)
            if section == "paths" and header is None:
                header = i
            continue
        if section != "paths":
            continue
        if s.startswith("#"):
            body = s[1:]
            if example is None and "=" in body and body.split("=", 1)[0].strip() == key:
                example = i
        elif "=" in s and s.split("=", 1)[0].strip() == key:
            assigned = i
    if assigned is not None:
        lines[assigned] = new
    elif example is not None:
        lines.insert(example + 1, new)
    elif header is not None:
        lines.insert(header + 1, new)
    else:
        lines = ["[paths]", new, ""] + lines
    return nl.join(lines) + nl


def read(config: Path | None = None) -> str | None:
    try:
        return (config or paths.vera_config()).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def current_ra2_dir(config: Path | None = None) -> str | None:
    text = read(config)
    return get_paths_key(text, "ra2_dir") if text is not None else None


def write_ra2_dir(game_dir: Path, config: Path | None = None) -> Path | None:
    """Point VERA20K at ``game_dir``. Creates config.toml if missing. Returns the backup path, if any.

    An existing config.toml is copied to config.toml.bak first.
    """
    config = config or paths.vera_config()
    value = Path(game_dir).as_posix()            # VERA20K wants forward slashes
    text = read(config)
    backup = None
    if text is None:
        # Same shape as VERA20K's own first launch: VERA.INI beside config.toml, not in the game folder.
        out = f"[paths]\nra2_dir = {_quote(value)}\nsettings_dir = \".\"\n"
    else:
        if get_paths_key(text, "ra2_dir") == value:
            return None
        backup = config.with_name(config.name + ".bak")
        shutil.copy2(config, backup)
        out = set_paths_key(text, "ra2_dir", value)
    config.parent.mkdir(parents=True, exist_ok=True)
    tmp = config.with_name(config.name + ".tmp")
    tmp.write_bytes(out.encode("utf-8"))
    tmp.replace(config)
    return backup
