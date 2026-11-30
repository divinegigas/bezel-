"""Check and copy the game folder into the launcher's own store."""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

REQUIRED = ("ra2.mix", "ra2md.mix")
# Nice to have: VERA20K reads them when present (language, music, expansion archives).
RECOMMENDED = ("language.mix", "langmd.mix", "theme.mix", "thememd.mix")
# Steam's own launcher plumbing; the engine never reads these.
SKIP_NAMES = {"steam_api.dll", "steam_api64.dll", "steam_appid.txt", "installscript.vdf"}

Progress = Callable[[int, int, str], None]


def _index(folder: Path) -> dict[str, Path]:
    """Lower-case name -> real entry for the files directly in ``folder``."""
    try:
        return {p.name.lower(): p for p in folder.iterdir() if p.is_file()}
    except OSError:
        return {}


@dataclass
class Check:
    folder: Path
    missing: list[str] = field(default_factory=list)
    optional_missing: list[str] = field(default_factory=list)
    size: int = 0
    files: int = 0

    @property
    def ok(self) -> bool:
        return self.folder.is_dir() and not self.missing


def check(folder: Path, measure: bool = True) -> Check:
    folder = Path(folder)
    idx = _index(folder)
    c = Check(folder, [n for n in REQUIRED if n not in idx], [n for n in RECOMMENDED if n not in idx])
    if measure and folder.is_dir():
        for f in _walk(folder):
            c.files += 1
            try:
                c.size += f.stat().st_size
            except OSError:
                pass
    return c


def _walk(folder: Path):
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames.sort()
        for n in sorted(filenames):
            if n.lower() in SKIP_NAMES:
                continue
            yield Path(dirpath) / n


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


class CopyError(RuntimeError):
    pass


def copy_game(src: Path, dest: Path, progress: Progress | None = None) -> Check:
    """Copy ``src`` into ``dest`` (a fresh folder), verifying each file's size, then swap it in.

    The copy goes to ``dest.partial`` first, so an interrupted import never leaves a half-copied
    game where the launcher expects a working one. The source is only read.
    """
    src, dest = Path(src), Path(dest)
    first = check(src, measure=False)
    if not first.ok:
        raise CopyError(f"{src} is missing {', '.join(first.missing) or 'everything'}")
    if dest.resolve() == src.resolve() or dest.resolve().is_relative_to(src.resolve()):
        raise CopyError("The game store can't be inside the folder being imported")
    files = list(_walk(src))
    total = sum(f.stat().st_size for f in files)
    tmp = dest.with_name(dest.name + ".partial")
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    done = 0
    for f in files:
        rel = f.relative_to(src)
        out = tmp / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        if progress:
            progress(done, total, str(rel))
        with open(f, "rb") as fi, open(out, "wb") as fo:
            while chunk := fi.read(4 << 20):
                fo.write(chunk)
                done += len(chunk)
                if progress:
                    progress(done, total, str(rel))
        shutil.copystat(f, out, follow_symlinks=True)
        if out.stat().st_size != f.stat().st_size:
            raise CopyError(f"Size mismatch after copying {rel}")
    if progress:
        progress(total, total, "Verifying")
    result = check(tmp)
    if not result.ok or result.files != len(files):
        raise CopyError("The copied folder failed verification")
    if dest.exists():
        old = dest.with_name(dest.name + ".old")
        if old.exists():
            shutil.rmtree(old)
        dest.rename(old)
        tmp.rename(dest)
        shutil.rmtree(old, ignore_errors=True)
    else:
        tmp.rename(dest)
    return check(dest)


def move_store(src: Path, dest: Path) -> None:
    """Move an existing game store (e.g. to a bigger drive)."""
    src, dest = Path(src), Path(dest)
    if dest.exists() and any(dest.iterdir()):
        raise CopyError(f"{dest} isn't empty")
    if dest.exists():
        dest.rmdir()
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dest))
