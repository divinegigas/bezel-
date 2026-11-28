"""DuckStation's PS1 game database: serial -> Redump-style name, and disc sets.

DuckStation is CC BY-NC-ND 4.0, so these files are *not* bundled: they're downloaded
from the DuckStation repo at runtime and cached (docs/RESEARCH.md section 3).
Parsed with a small line-based reader (only the fields we need), stored as JSON.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .. import net, paths

BASE_URL = "https://raw.githubusercontent.com/stenzek/duckstation/master/data/resources/"
FILES = ("gamedb.yaml", "discsets.yaml")
_TOP = re.compile(r"^([A-Za-z0-9_\-\.]+):\s*$")
_FIELD = re.compile(r"^  (name|saveName):\s*(.*?)\s*$")
_ITEM = re.compile(r"^\s{2,}-\s*(\S+)\s*$")


def _unquote(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] == '"':
        return re.sub(r'\\(.)', r'\1', v[1:-1])
    if len(v) >= 2 and v[0] == v[-1] == "'":
        return v[1:-1].replace("''", "'")
    return v


@dataclass
class GameDB:
    names: dict[str, list[str]] = field(default_factory=dict)   # serial -> [name, saveName]
    aliases: dict[str, str] = field(default_factory=dict)       # code -> canonical serial
    first_disc: dict[str, str] = field(default_factory=dict)    # any disc serial -> disc 1 serial
    _by_save: dict[str, str] = field(default_factory=dict, repr=False)

    # ---------------------------------------------------------- lookups
    def canonical(self, serial: str) -> str:
        s = serial.upper()
        if s in self.names:
            return s
        return self.aliases.get(s, s)

    def save_name(self, serial: str) -> str | None:
        e = self.names.get(self.canonical(serial))
        if not e:
            return None
        return e[1] or None

    def name(self, serial: str) -> str | None:
        e = self.names.get(self.canonical(serial))
        return e[0] if e else None

    def disc_set_first(self, serial: str) -> str:
        s = self.canonical(serial)
        return self.first_disc.get(s, s)

    def serial_for_title(self, title: str) -> str | None:
        """Filename fallback: Redump-named file stem -> serial via saveName."""
        if not self._by_save:
            for s, (_, save) in self.names.items():
                if save:
                    self._by_save.setdefault(save.lower(), s)
        return self._by_save.get(title.lower())

    def __len__(self) -> int:
        return len(self.names)

    # ---------------------------------------------------------- parsing
    @classmethod
    def parse(cls, gamedb_text: str, discsets_text: str = "") -> "GameDB":
        db = cls()
        cur: str | None = None
        in_codes = False
        for line in gamedb_text.splitlines():
            if not line or line.lstrip().startswith("#"):
                continue
            m = _TOP.match(line)
            if m:
                cur = m.group(1).upper()
                db.names[cur] = ["", ""]
                in_codes = False
                continue
            if cur is None:
                continue
            m = _FIELD.match(line)
            if m:
                db.names[cur][0 if m.group(1) == "name" else 1] = _unquote(m.group(2))
                in_codes = False
                continue
            if line.startswith("  codes:"):
                in_codes = True
                continue
            if in_codes:
                m = _ITEM.match(line)
                if m:
                    code = m.group(1).upper()
                    if code != cur:
                        db.aliases.setdefault(code, cur)
                    continue
                if not line.startswith("    "):
                    in_codes = False

        serials: list[str] | None = None
        def flush():
            if serials:
                for s in serials:
                    db.first_disc[s] = serials[0]
        in_serials = False
        for line in discsets_text.splitlines():
            if line.startswith("- "):
                flush()
                serials, in_serials = [], False
            elif line.startswith("  serials:"):
                in_serials = True
            elif in_serials:
                m = _ITEM.match(line)
                if m and serials is not None:
                    serials.append(m.group(1).upper())
                elif not line.startswith("    "):
                    in_serials = False
        flush()
        return db

    def to_json(self) -> dict:
        return {"names": self.names, "aliases": self.aliases, "first_disc": self.first_disc}

    @classmethod
    def from_json(cls, d: dict) -> "GameDB":
        return cls(names=d.get("names", {}), aliases=d.get("aliases", {}), first_disc=d.get("first_disc", {}))


def _db_dir() -> Path:
    return paths.cache_dir() / "duckstation"


def load(download: bool = True, directory: Path | None = None) -> GameDB | None:
    """Load the cached database, downloading it once if allowed."""
    d = directory or _db_dir()
    js = d / "gamedb.json"
    if js.is_file():
        try:
            return GameDB.from_json(json.loads(js.read_text()))
        except (OSError, ValueError):
            pass
    if not download:
        return None
    return update(d)


def update(directory: Path | None = None) -> GameDB:
    d = paths.ensure_in_home(directory or _db_dir())
    d.mkdir(parents=True, exist_ok=True)
    texts = {}
    for f in FILES:
        texts[f] = net.get_bytes(BASE_URL + f).decode("utf-8", "replace")
    db = GameDB.parse(texts["gamedb.yaml"], texts["discsets.yaml"])
    (d / "gamedb.json").write_text(json.dumps(db.to_json(), separators=(",", ":")))
    return db
