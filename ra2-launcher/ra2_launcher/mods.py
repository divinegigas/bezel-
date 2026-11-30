"""Install mods into VERA20K's Mods folder and list them, the same way VERA20K's own Add Mod does.

What VERA20K 0.4.3's Options -> Mods -> Add Mod -> Install Only does (src/util/mod_package.rs):
the download (zip or folder) is unpacked as-is into a hidden ``Mods/.vera20k-import-*`` folder, which
must have game files at its top level, then renamed to ``Mods/<download name>``. The zip isn't kept and
config.toml isn't touched (only Install & Play writes ``[paths] mod``). This module does exactly that,
under the same ``Mods/.vera20k-import.lock``, so a mod added here looks the same to VERA20K as one added
in the game.

One addition: if the top level has no game files (an extra wrapper folder, which VERA20K would refuse),
the wrapper is peeled off instead of failing.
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

# VERA20K's is_game_root(): a top-level file with one of these extensions, or one of the asset folders.
GAME_EXT = {".aud", ".bag", ".bik", ".csf", ".fnt", ".hva", ".ini", ".map", ".mix", ".mpr", ".pal", ".pcx",
            ".pkt", ".png", ".shp", ".sno", ".tem", ".urb", ".vpl", ".vxl", ".wav", ".yrm"}
# Subfolders VERA20K does read inside a mod (``hd_art`` is where an HD art pack lives).
ASSET_DIRS = {"ini", "resources", "maps", "mixfiles", "taunts", "hd_art"}
IGNORED = {"__macosx", "thumbs.db", "desktop.ini"}
SAFE_NAME = re.compile(r"[^A-Za-z0-9 _.\-+()]")


class ModError(RuntimeError):
    pass


@dataclass
class ImportResult:
    name: str
    dest: Path
    files: int
    subfolders: list[str] = field(default_factory=list)   # top-level folders VERA20K won't read
    unwrapped: str = ""                                    # wrapper folder(s) peeled off, if any
    has_hd_art: bool = False


def ignored(name: str) -> bool:
    return name.startswith(".") or name.lower() in IGNORED


def list_mods(mods: Path | None = None) -> list[str]:
    mods = mods or paths.mods_dir()
    try:
        return sorted((p.name for p in mods.iterdir() if p.is_dir() and not ignored(p.name)), key=str.lower)
    except OSError:
        return []


def is_game_root(folder: Path) -> bool:
    """VERA20K's test for 'this folder holds a mod's files'."""
    try:
        for p in folder.iterdir():
            if ignored(p.name) or p.is_symlink():
                continue
            if p.is_dir() and p.name.lower() in ASSET_DIRS:
                return True
            if p.is_file() and p.suffix.lower() in GAME_EXT:
                return True
    except OSError:
        pass
    return False


def _game_files_in(folder: Path) -> int:
    try:
        return sum(1 for p in folder.iterdir() if not ignored(p.name) and
                   ((p.is_file() and p.suffix.lower() in GAME_EXT) or (p.is_dir() and p.name.lower() in ASSET_DIRS)))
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
        subs = [p for p in cur.iterdir() if p.is_dir() and not ignored(p.name)]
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
    """The folder name VERA20K's Add Mod would use: the download's name without .zip."""
    stem = source.name.strip()
    for ext in (".zip", ".7z"):
        if stem.lower().endswith(ext):
            stem = stem[: -len(ext)]
    return clean_name(stem) or "Imported Mod"


def looks_hd(folder: Path) -> bool:
    return any(p.is_dir() and p.name.lower() == "hd_art" for p in folder.iterdir()) if folder.is_dir() else False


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


class _Lock:
    """VERA20K's own import lock (Mods/.vera20k-import.lock), so we never race an in-game Add Mod."""

    def __init__(self, mods: Path):
        self.path = mods / ".vera20k-import.lock"
        self.f = None

    def __enter__(self):
        import fcntl
        self.f = open(self.path, "a")
        try:
            fcntl.flock(self.f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            self.f.close()
            raise ModError("VERA20K is adding a mod right now; try again when it's done") from e
        return self

    def __exit__(self, *exc):
        self.f.close()


def _copy_tree(src: Path, dst: Path) -> None:
    for p in src.iterdir():
        if ignored(p.name) or p.is_symlink():
            continue
        if p.is_dir():
            (dst / p.name).mkdir(exist_ok=True)
            _copy_tree(p, dst / p.name)
        else:
            shutil.copy2(p, dst / p.name)


def import_mod(source: Path, name: str | None = None, mods: Path | None = None, replace: bool = False,
               progress: Progress | None = None) -> ImportResult:
    """Install ``source`` (zip, 7z or folder) as ``Mods/<name>``. Never touches other mods or config."""
    source = Path(source)
    mods = mods or paths.mods_dir()
    name = clean_name(name or suggest_name(source))
    if not name:
        raise ModError("The mod needs a name")
    dest = mods / name
    if dest.exists() and not replace:
        raise ModError(f"A mod called {name} is already installed")
    if source.is_dir() and mods.resolve().is_relative_to(source.resolve()):
        raise ModError("Choose the mod's folder outside the Mods folder itself")
    mods.mkdir(parents=True, exist_ok=True)
    with _Lock(mods):
        staged = Path(tempfile.mkdtemp(prefix=".vera20k-import-", dir=mods))
        try:
            if source.is_dir():
                if progress:
                    progress(0, 0, f"Copying {source.name}")
                _copy_tree(source, staged)
            else:
                _extract(source, staged, progress)
            unwrapped = ""
            if not is_game_root(staged):
                root = find_mod_root(staged)
                if root == staged or not is_game_root(root):
                    raise ModError("No game files found at the top level. Choose the download, or the folder "
                                   "that contains the mod's game files")
                unwrapped = root.relative_to(staged).as_posix()
                inner = Path(tempfile.mkdtemp(prefix=".vera20k-import-", dir=mods))
                for p in root.iterdir():
                    shutil.move(str(p), str(inner / p.name))
                shutil.rmtree(staged)
                staged = inner
            subfolders = sorted(p.name for p in staged.iterdir()
                                if p.is_dir() and not ignored(p.name) and p.name.lower() not in ASSET_DIRS)
            files = sum(1 for _ in staged.rglob("*") if _.is_file())
            hd = looks_hd(staged)
            if progress:
                progress(1, 1, f"Installing {name}")
            if dest.exists():
                old = dest.with_name(f".{dest.name}.replaced")
                if old.exists():
                    shutil.rmtree(old)
                dest.rename(old)
                staged.rename(dest)
                shutil.rmtree(old, ignore_errors=True)
            else:
                staged.rename(dest)
        except BaseException:
            shutil.rmtree(staged, ignore_errors=True)
            raise
    return ImportResult(name, dest, files, subfolders, unwrapped, hd)
