"""Install mods into VERA20K's Mods folder and list them.

VERA20K reads a mod's files from directly inside ``Mods/<Name>/`` (loose files override the game's,
``expandmdNN.mix`` archives override in number order). Mod downloads often wrap that in one or more
extra folders, so the import looks for the folder that actually holds the game files and installs
its contents.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import paths

Progress = Callable[[int, int, str], None]

# File types the engine reads from a mod folder.
GAME_EXT = {".mix", ".ini", ".shp", ".vxl", ".hva", ".pal", ".csf", ".tem", ".sno", ".urb", ".ubn", ".des",
            ".lun", ".tmp", ".wav", ".aud", ".bag", ".idx", ".bik", ".yrm", ".map", ".mpr", ".mmx", ".pcx",
            ".fnt", ".wasm"}
DOC_EXT = {".txt", ".md", ".pdf", ".url", ".htm", ".html", ".rtf", ".nfo", ".jpg", ".png"}
SAFE_NAME = re.compile(r"[^A-Za-z0-9 _.\-+()]")


class ModError(RuntimeError):
    pass


@dataclass
class ImportResult:
    name: str
    dest: Path
    files: int
    subfolders: list[str] = field(default_factory=list)   # nested folders VERA20K won't read
    root_in_archive: str = ""


def list_mods(mods: Path | None = None) -> list[str]:
    mods = mods or paths.mods_dir()
    try:
        return sorted((p.name for p in mods.iterdir() if p.is_dir() and not p.name.startswith(".")),
                      key=str.lower)
    except OSError:
        return []


def _game_files_in(folder: Path) -> int:
    try:
        return sum(1 for p in folder.iterdir() if p.is_file() and p.suffix.lower() in GAME_EXT)
    except OSError:
        return 0


def find_mod_root(top: Path) -> Path:
    """The folder that holds the mod's files.

    Prefers a folder with ``mod.ini``; else peels off wrapper folders (a folder with no game files and
    exactly one subfolder); else, if the files sit deeper, picks the folder with the most game files.
    """
    for dirpath, _dirs, files in os.walk(top):
        if any(f.lower() == "mod.ini" for f in files):
            return Path(dirpath)
    cur = top
    while True:
        subs = [p for p in cur.iterdir() if p.is_dir() and not p.name.startswith((".", "__MACOSX"))]
        if _game_files_in(cur) == 0 and len(subs) == 1:
            cur = subs[0]
            continue
        break
    if _game_files_in(cur):
        return cur
    best, best_n = cur, 0
    for dirpath, _dirs, _files in os.walk(cur):
        n = _game_files_in(Path(dirpath))
        if n > best_n:
            best, best_n = Path(dirpath), n
    return best


def suggest_name(source: Path) -> str:
    stem = source.name
    for ext in (".zip", ".7z"):
        if stem.lower().endswith(ext):
            stem = stem[: -len(ext)]
    if re.search(r"hd[\s_-]?2d", stem, re.I):
        return "YuriHD2D"
    return clean_name(stem) or "Mod"


def clean_name(name: str) -> str:
    return SAFE_NAME.sub("", name).strip(" .")


def _extract(archive: Path, into: Path, progress: Progress | None) -> None:
    low = archive.name.lower()
    if low.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            members = z.infolist()
            total = sum(m.file_size for m in members) or 1
            done = 0
            root = into.resolve()
            for m in members:
                target = (into / m.filename).resolve()
                if not target.is_relative_to(root):
                    raise ModError(f"Unsafe path in archive: {m.filename}")
                if progress:
                    progress(done, total, m.filename)
                z.extract(m, into)
                done += m.file_size
        return
    if low.endswith(".7z"):
        exe = shutil.which("7z") or shutil.which("7za") or shutil.which("7zz")
        if progress:
            progress(0, 0, f"Extracting {archive.name} (this can take a few minutes)")
        if exe:
            r = subprocess.run([exe, "x", "-y", f"-o{into}", str(archive)], capture_output=True, text=True)
            if r.returncode != 0:
                raise ModError(f"7z failed: {r.stderr.strip() or r.stdout.strip()[-400:]}")
            return
        try:
            import py7zr
        except ImportError as e:
            raise ModError("Can't open .7z files: install p7zip (sudo dnf install p7zip-plugins) "
                           "or extract the archive and import the folder") from e
        with py7zr.SevenZipFile(archive) as z:
            z.extractall(into)
        return
    raise ModError(f"Unsupported file: {archive.name} (use a .zip, .7z or a folder)")


def import_mod(source: Path, name: str | None = None, mods: Path | None = None, replace: bool = False,
               progress: Progress | None = None) -> ImportResult:
    """Install ``source`` (zip, 7z or folder) as ``Mods/<name>``. Never touches other mods."""
    source = Path(source)
    mods = mods or paths.mods_dir()
    name = clean_name(name or suggest_name(source))
    if not name:
        raise ModError("The mod needs a name")
    dest = mods / name
    if dest.exists() and not replace:
        raise ModError(f"A mod called {name} is already installed")
    mods.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".import-", dir=mods) as tmpd:
        tmp = Path(tmpd)
        if source.is_dir():
            top = source
        else:
            top = tmp / "x"
            top.mkdir()
            _extract(source, top, progress)
        root = find_mod_root(top)
        if _game_files_in(root) == 0 and not any((root / n).is_file() for n in ("mod.ini", "MOD.INI")):
            raise ModError("Couldn't find any game files (.mix, .ini, .shp, ...) in that download")
        staged = tmp / "staged"
        files, subfolders = 0, []
        entries = sorted(root.iterdir())
        for i, p in enumerate(entries):
            if progress:
                progress(i, len(entries), f"Installing {p.name}")
            if p.is_dir():
                if p.name.startswith((".", "__MACOSX")):
                    continue
                subfolders.append(p.name)
                shutil.copytree(p, staged / p.name)
            else:
                staged.mkdir(exist_ok=True)
                shutil.copy2(p, staged / p.name)
                files += 1
        staged.mkdir(exist_ok=True)
        if dest.exists():
            shutil.rmtree(dest)
        shutil.move(str(staged), str(dest))
    return ImportResult(name, dest, files, subfolders, str(root.relative_to(top)) if root != top else "")
