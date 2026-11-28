"""Manifest of everything Bezel Builder has written, with backups and full undo.

Every file we create or modify is recorded the first time we touch it:
- ``created``: it didn't exist before -> undo deletes it;
- otherwise a byte-exact backup is taken -> undo restores it.
If the user edited the file after our last write (hash differs), undo doesn't clobber
their edits: it reverts only the keys we set, to their original values.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import cfgfile, paths

VERSION = 1


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_sha(path: Path) -> str | None:
    try:
        return sha256(Path(path).read_bytes())
    except OSError:
        return None


@dataclass
class FileRecord:
    path: str
    kind: str                    # "ra-cfg" | "ini" | "overlay-cfg" | "image"
    created: bool
    backup: str | None = None
    written_sha: str | None = None
    game: str = ""
    section: str = ""            # INI section for kind == "ini"
    keys: dict[str, str | None] = field(default_factory=dict)  # our keys -> original value (None = absent)


@dataclass
class UndoReport:
    deleted: list[str] = field(default_factory=list)
    restored: list[str] = field(default_factory=list)
    reverted_keys: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (f"{len(self.deleted)} deleted, {len(self.restored)} restored from backup, "
                f"{len(self.reverted_keys)} key-reverted (edited since), {len(self.missing)} already gone, "
                f"{len(self.errors)} errors")


class Manifest:
    def __init__(self, root: Path | None = None):
        self.root = Path(root) if root else paths.data_dir()
        self.path = self.root / "manifest.json"
        self.backup_dir = self.root / "backups"
        self.files: dict[str, FileRecord] = {}
        self.dirs: list[str] = []            # directories we created (removed on undo if empty)
        self.runs: list[dict] = []
        self._load()

    # ------------------------------------------------------------ persistence
    def _load(self) -> None:
        try:
            d = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return
        self.files = {k: FileRecord(**v) for k, v in d.get("files", {}).items()}
        self.dirs = d.get("dirs", [])
        self.runs = d.get("runs", [])

    def save(self) -> None:
        paths.ensure_in_home(self.path)
        self.root.mkdir(parents=True, exist_ok=True)
        d = {"version": VERSION, "files": {k: vars(v) for k, v in sorted(self.files.items())},
             "dirs": self.dirs, "runs": self.runs[-200:]}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, indent=1))
        os.replace(tmp, self.path)

    # ------------------------------------------------------------ recording
    def _ensure_dir(self, d: Path) -> None:
        missing = []
        p = d
        while not p.exists():
            missing.append(p)
            p = p.parent
        for m in reversed(missing):
            paths.ensure_in_home(m)
            m.mkdir()
            self.dirs.append(str(m))

    def _backup(self, path: Path) -> str:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        rel = str(path).lstrip("/").replace("/", "__")
        dest = self.backup_dir / stamp / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
        return str(dest)

    def track(self, path: Path, kind: str, game: str = "", section: str = "") -> FileRecord:
        """Call before writing ``path``. Backs up a pre-existing file the first time."""
        path = paths.ensure_in_home(Path(path))
        key = str(path)
        rec = self.files.get(key)
        if rec is None:
            exists = path.exists()
            rec = FileRecord(key, kind, created=not exists, game=game, section=section)
            if exists:
                rec.backup = self._backup(path)
            self.files[key] = rec
        return rec

    def write_bytes(self, path: Path, data: bytes, kind: str, game: str = "",
                    keys_prev: dict[str, str | None] | None = None, section: str = "") -> None:
        path = Path(path)
        rec = self.track(path, kind, game, section)
        if keys_prev:
            for k, v in keys_prev.items():
                rec.keys.setdefault(k, v)  # keep the ORIGINAL value from our first write
        self._ensure_dir(path.parent)
        tmp = path.with_name(path.name + ".bbtmp")
        tmp.write_bytes(data)
        os.replace(tmp, path)
        rec.written_sha = sha256(data)

    def is_managed(self, path: Path) -> bool:
        return str(Path(path)) in self.files

    def log_run(self, **info) -> None:
        self.runs.append({"time": time.strftime("%Y-%m-%d %H:%M:%S"), **info})

    # ------------------------------------------------------------ undo
    def undo(self, only: set[str] | None = None) -> UndoReport:
        """Revert everything (or only the given paths) and forget it."""
        rep = UndoReport()
        for key in sorted(self.files):
            if only is not None and key not in only:
                continue
            rec = self.files[key]
            p = Path(key)
            try:
                self._undo_one(rec, p, rep)
                del self.files[key]
            except OSError as e:
                rep.errors.append(f"{key}: {e}")
        if only is None or not self.files:
            for d in sorted(self.dirs, key=len, reverse=True):
                try:
                    os.rmdir(d)
                except OSError:
                    pass
            self.dirs = [d for d in self.dirs if os.path.isdir(d)]
        self.log_run(action="undo", **{k: len(v) for k, v in vars(rep).items()})
        self.save()
        return rep

    def _undo_one(self, rec: FileRecord, p: Path, rep: UndoReport) -> None:
        cur = file_sha(p)
        if cur is None:
            if rec.backup and not rec.created:
                shutil.copy2(rec.backup, p)
                rep.restored.append(str(p))
            else:
                rep.missing.append(str(p))
            return
        untouched = cur == rec.written_sha
        if rec.created:
            if untouched or rec.kind in ("image", "overlay-cfg"):
                p.unlink()
                rep.deleted.append(str(p))
                return
            self._revert_keys(rec, p, remove_all=True)
            rep.reverted_keys.append(str(p))
            return
        if untouched and rec.backup and Path(rec.backup).is_file():
            shutil.copy2(rec.backup, p)
            rep.restored.append(str(p))
            return
        self._revert_keys(rec, p, remove_all=False)
        rep.reverted_keys.append(str(p))

    def _revert_keys(self, rec: FileRecord, p: Path, remove_all: bool) -> None:
        text = p.read_text(errors="surrogateescape")
        vals = {k: (None if remove_all else v) for k, v in rec.keys.items()}
        if rec.kind == "ra-cfg":
            new, _ = cfgfile.ra_set(text, vals)
        elif rec.kind == "ini":
            new, _ = cfgfile.ini_set(text, rec.section, vals)
            new = cfgfile.ini_remove_empty_section(new, rec.section)
        else:
            return
        if not new.strip() and rec.created:
            p.unlink()
            return
        p.write_text(new, errors="surrogateescape")
