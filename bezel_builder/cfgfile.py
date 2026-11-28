"""Line-preserving editors for RetroArch .cfg and DuckStation .ini files.

Only the keys we own are touched; every other line (comments, ordering, unknown keys)
is kept byte-for-byte. Each edit returns the previous values so undo can revert just
our keys if the user changed the file after we wrote it.
"""
from __future__ import annotations

import re

_RA_LINE = re.compile(r'^\s*([A-Za-z0-9_\-\.]+)\s*=\s*(.*?)\s*$')


def _ra_unquote(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] == '"':
        return v[1:-1]
    return v


def ra_parse(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        if line.lstrip().startswith("#"):
            continue
        m = _RA_LINE.match(line)
        if m:
            out[m.group(1)] = _ra_unquote(m.group(2))
    return out


def ra_set(text: str, values: dict[str, str | None]) -> tuple[str, dict[str, str | None]]:
    """Set (or with value None, remove) keys. Returns (new_text, previous values)."""
    lines = text.splitlines()
    prev: dict[str, str | None] = {k: None for k in values}
    done: set[str] = set()
    out = []
    for line in lines:
        m = _RA_LINE.match(line) if not line.lstrip().startswith("#") else None
        if m and m.group(1) in values:
            k = m.group(1)
            if k in done:  # duplicate key: RetroArch uses the last; we keep a single line
                prev[k] = _ra_unquote(m.group(2))
                continue
            prev[k] = _ra_unquote(m.group(2))
            done.add(k)
            if values[k] is not None:
                out.append(f'{k} = "{values[k]}"')
            continue
        out.append(line)
    for k, v in values.items():
        if k not in done and v is not None:
            out.append(f'{k} = "{v}"')
    new = "\n".join(out)
    return (new + "\n") if new else "", prev


# ----------------------------------------------------------------- INI

def ini_get_section(text: str, section: str) -> dict[str, str]:
    cur, out = None, {}
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            cur = s[1:-1].strip()
        elif cur == section and "=" in s and not s.startswith(("#", ";")):
            k, _, v = s.partition("=")
            out[k.strip()] = v.strip()
    return out


def ini_set(text: str, section: str, values: dict[str, str | None]) -> tuple[str, dict[str, str | None]]:
    """Set/remove keys in one section, creating the section at the end if needed."""
    lines = text.splitlines()
    prev: dict[str, str | None] = {k: None for k in values}
    out: list[str] = []
    cur = None
    done: set[str] = set()
    section_seen = False

    def flush_missing():
        for k, v in values.items():
            if k not in done and v is not None:
                out.append(f"{k} = {v}")
                done.add(k)

    for line in lines:
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            if cur == section:
                # leaving our section: append keys we haven't placed yet, before trailing blanks
                trail = []
                while out and not out[-1].strip():
                    trail.append(out.pop())
                flush_missing()
                out.extend(reversed(trail))
            cur = s[1:-1].strip()
            if cur == section:
                section_seen = True
            out.append(line)
            continue
        if cur == section and "=" in s and not s.startswith(("#", ";")):
            k = s.partition("=")[0].strip()
            if k in values:
                prev[k] = s.partition("=")[2].strip()
                if k not in done and values[k] is not None:
                    out.append(f"{k} = {values[k]}")
                    done.add(k)
                elif values[k] is None:
                    done.add(k)
                continue
        out.append(line)
    if cur == section:
        while out and not out[-1].strip():
            out.pop()
        flush_missing()
    if not section_seen and any(v is not None for v in values.values()):
        if out and out[-1].strip():
            out.append("")
        out.append(f"[{section}]")
        flush_missing()
    # Drop a section we emptied entirely (only if we created it is decided by the caller).
    new = "\n".join(out)
    return (new + "\n") if new else "", prev


def ini_remove_empty_section(text: str, section: str) -> str:
    """Remove ``[section]`` if it has no keys left."""
    if ini_get_section(text, section):
        return text
    lines = text.splitlines()
    out, skip = [], False
    for line in lines:
        s = line.strip()
        if s.startswith("[") and s.endswith("]"):
            skip = s[1:-1].strip() == section
            if skip:
                while out and not out[-1].strip():
                    out.pop()
                continue
        if not skip:
            out.append(line)
    new = "\n".join(out).strip("\n")
    return (new + "\n") if new else ""
