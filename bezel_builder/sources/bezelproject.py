"""The Bezel Project as a bezel source.

Only the matched PNGs are downloaded (raw.githubusercontent.com), never whole repos.
Downloads are cached by git blob id so multi-disc games that share artwork are fetched
once, and later runs work offline.
"""
from __future__ import annotations

import os
import re
import threading
from pathlib import Path

from .. import net, paths
from . import BezelEntry
from . import index as ix


def _safe(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name)


class BezelProjectSource:
    def __init__(self, style: str = "theme", cache_root: Path | None = None, offline: bool = False):
        if style not in ix.STYLES:
            raise ValueError(f"unknown style {style!r}")
        self.style = style
        self.id = style
        self.label = ix.STYLE_LABELS[style]
        self.cache_root = cache_root or paths.cache_dir()
        self.offline = offline
        self._indexes: dict[str, ix.RepoIndex | None] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------ index
    @property
    def index_dir(self) -> Path:
        return self.cache_root / "index"

    def index(self, system: str) -> ix.RepoIndex | None:
        with self._lock:
            if system not in self._indexes:
                self._indexes[system] = ix.load_index(ix.repo_name(self.style, system), self.index_dir)
            return self._indexes[system]

    def refresh(self, system: str) -> ix.RepoIndex:
        idx = ix.refresh_index(self.style, system, self.index_dir)
        with self._lock:
            self._indexes[system] = idx
        return idx

    def has_system(self, system: str) -> bool:
        return self.index(system) is not None

    def entries(self, system: str) -> list[BezelEntry]:
        idx = self.index(system)
        if not idx:
            return []
        return [BezelEntry(self.id, system, name, p, blob) for name, (p, blob) in idx.games.items()]

    def system_fallbacks(self, system: str) -> list[BezelEntry]:
        idx = self.index(system)
        if not idx:
            return []
        out = [BezelEntry(self.id, system, Path(p).stem, p, blob, is_system=True) for p, blob in idx.system_pngs]
        # Prefer the generic one (e.g. MAME-Horizontal over MAME-Vertical, non-Japan variants first).
        out.sort(key=lambda e: (("vertical" in e.name.lower()) + ("japan" in e.name.lower()), e.name))
        return out

    # ------------------------------------------------------------ files
    def _cache_file(self, entry: BezelEntry) -> Path:
        d = self.cache_root / "bezels" / self.style / entry.system
        if entry.blob:
            return d / "blobs" / f"{entry.blob}.png"
        return d / "named" / f"{_safe(entry.name)}.png"

    def cached_path(self, entry: BezelEntry) -> Path | None:
        p = self._cache_file(entry)
        return p if p.is_file() else None

    def fetch(self, entry: BezelEntry) -> Path:
        p = self._cache_file(entry)
        if p.is_file():
            return p
        if self.offline:
            raise net.DownloadError(f"offline and not cached: {entry.name}")
        idx = self.index(entry.system)
        repo = idx.repo if idx else ix.repo_name(self.style, entry.system)
        branch = idx.branch if idx else "master"
        url = net.raw_github_url(ix.OWNER, repo, branch, entry.path)
        paths.ensure_in_home(p)
        net.download(url, p)
        return p


class LocalSource:
    """A folder laid out like a Bezel Project checkout, or just a folder of PNGs per system.

    Accepted layouts under ``root``:
      <root>/retroarch/overlay/GameBezels/<System>/<Game>.png   (a cloned bezel repo)
      <root>/<System>/<Game>.png
    System fallbacks: PNGs directly in ``<root>/retroarch/overlay/`` or ``<root>/<System>/_system/``.
    """

    def __init__(self, root: Path, id: str = "local", label: str = "Local folder"):
        self.root = Path(root)
        self.id = id
        self.label = label

    def _game_dirs(self, system: str) -> list[Path]:
        return [self.root / "retroarch/overlay/GameBezels" / system, self.root / system]

    def has_system(self, system: str) -> bool:
        return any(d.is_dir() for d in self._game_dirs(system))

    def entries(self, system: str) -> list[BezelEntry]:
        out, seen = [], set()
        for d in self._game_dirs(system):
            if not d.is_dir():
                continue
            for f in sorted(d.glob("*.png")):
                if f.stem not in seen:
                    seen.add(f.stem)
                    out.append(BezelEntry(self.id, system, f.stem, str(f)))
        return out

    def system_fallbacks(self, system: str) -> list[BezelEntry]:
        dirs = [self.root / system / "_system"]
        gb = self.root / "retroarch/overlay/GameBezels"
        # Top-level overlay PNGs belong to the repo's (single) system; don't offer them to others.
        if gb.is_dir() and [p.name for p in gb.iterdir() if p.is_dir()] == [system]:
            dirs.append(self.root / "retroarch/overlay")
        out = []
        for d in dirs:
            if d.is_dir():
                out += [BezelEntry(self.id, system, f.stem, str(f), is_system=True) for f in sorted(d.glob("*.png"))]
        return out

    def cached_path(self, entry: BezelEntry) -> Path | None:
        p = Path(entry.path)
        return p if p.is_file() else None

    def fetch(self, entry: BezelEntry) -> Path:
        p = Path(entry.path)
        if not p.is_file():
            raise FileNotFoundError(p)
        return p


def file_entry(path: Path, system: str) -> BezelEntry:
    """A user-picked PNG, as an entry."""
    path = Path(os.path.abspath(path))
    return BezelEntry("file", system, path.stem, str(path))
