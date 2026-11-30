"""Command line. No arguments opens the GUI."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__, core, engine, gamefiles, mods, paths, veraconfig
from .settings import Settings


def _bar(done: int, total: int, msg: str) -> None:
    if total:
        pct = done * 100 // total
        sys.stderr.write(f"\r[{'#' * (pct // 4):<25}] {pct:3d}%  {msg[-50:]:<50}")
    else:
        sys.stderr.write(f"\r{msg[-80:]:<80}")
    sys.stderr.flush()


def cmd_detect(a, s: Settings) -> int:
    st = core.status(s)
    print(f"Game store:     {st.store}  ({'OK' if st.game_ok else 'missing ' + ', '.join(st.game.missing)})")
    print(f"VERA20K config: {paths.vera_config()}  ra2_dir = {st.vera_ra2_dir or '(not set)'}"
          + ("" if st.config_ok or not st.game_ok else "  <- not pointing at the store"))
    print(f"Engine:         {st.engine.path} ({st.engine.kind}, {st.engine.version})" if st.engine
          else "Engine:         not found")
    v = engine.vulkan_status()
    print(f"Vulkan:         {'OK' if v.ok else 'MISSING'} - {v.detail}")
    print(f"Mods:           {', '.join(st.mods) or '(none)'}")
    srcs = core.find_sources()
    print("Steam installs: " + (", ".join(map(str, srcs)) if srcs else "none found"))
    for src in srcs:
        c = gamefiles.check(src)
        print(f"  {src}: {gamefiles.human_size(c.size)}, {c.files} files, "
              f"{'required files present' if c.ok else 'MISSING ' + ', '.join(c.missing)}")
    return 0


def cmd_import(a, s: Settings) -> int:
    if a.store:
        s.game_store = str(Path(a.store).expanduser().resolve())
    src = Path(a.source).expanduser() if a.source else None
    if src is None:
        srcs = core.find_sources()
        if not srcs:
            print("No Steam install of Red Alert 2 found. Pass the game folder: import --from PATH", file=sys.stderr)
            return 1
        src = srcs[0]
    print(f"Copying {src} -> {s.store}")
    try:
        core.import_game(s, src, _bar)
    except gamefiles.CopyError as e:
        print(f"\nError: {e}", file=sys.stderr)
        return 1
    print(f"\nDone. VERA20K now reads the game from {s.store}")
    return 0


def cmd_mods(a, s: Settings) -> int:
    for m in mods.list_mods():
        print(m)
    return 0


def cmd_import_mod(a, s: Settings) -> int:
    try:
        r = mods.import_mod(Path(a.path).expanduser(), a.name, replace=a.replace, progress=_bar)
    except mods.ModError as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    print(f"\nInstalled {r.name}: {r.files} files in {r.dest}"
          + (f" (unwrapped from {r.unwrapped}/)" if r.unwrapped else ""))
    if r.subfolders:
        print(f"Warning: VERA20K doesn't read these subfolders of a mod: {', '.join(r.subfolders)}")
    if r.has_hd_art:
        now = core.set_hd_art(s, True)
        print("HD art switched on in VERA.INI" if now else "HD art will be switched on after the game's first start")
    return 0


def cmd_hd(a, s: Settings) -> int:
    if a.state is None:
        print("on" if core.hd_art(s) else "off")
        return 0
    now = core.set_hd_art(s, a.state == "on")
    print(f"HD art {a.state}" + ("" if now else " (applied after the game's first start creates VERA.INI)"))
    return 0


def cmd_play(a, s: Settings) -> int:
    st = core.status(s)
    if not st.engine:
        print("VERA20K engine not found", file=sys.stderr)
        return 1
    if st.game_ok and not st.config_ok:
        core.link_config(s)
    core.apply_pending(s)
    mod = None if a.no_mod else (a.mod if a.mod is not None else core.mod_arg(s.last_mod))
    p = engine.start(st.engine, mod)
    code = p.wait()
    core.apply_pending(s)
    if code:
        print(engine.tail(engine.launch_log()), file=sys.stderr)
        print(f"\nVERA20K exited with code {code}. Full log: {engine.launch_log()}", file=sys.stderr)
    return code


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv == ["gui"]:
        from .gui.app import main as gui_main
        return gui_main([])
    ap = argparse.ArgumentParser(prog="ra2-launcher", description="Red Alert 2 launcher for VERA20K")
    ap.add_argument("--version", action="version", version=f"ra2-launcher {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("gui", help="open the desktop app (default)")
    sub.add_parser("detect", help="show what was found")
    p = sub.add_parser("import", help="copy the game files from Steam (or --from PATH) into the launcher")
    p.add_argument("--from", dest="source")
    p.add_argument("--store", help="where to keep the game files (default ~/.local/share/RA2Launcher/game)")
    sub.add_parser("mods", help="list installed mods")
    p = sub.add_parser("import-mod", help="install a mod from a .zip, .7z or folder")
    p.add_argument("path")
    p.add_argument("--name")
    p.add_argument("--replace", action="store_true")
    p = sub.add_parser("hd", help="show or set VERA20K's HD art option ([VERA] HdArt in VERA.INI)")
    p.add_argument("state", nargs="?", choices=["on", "off"])
    p = sub.add_parser("play", help="start the game")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--mod")
    g.add_argument("--no-mod", action="store_true")
    a = ap.parse_args(argv)
    s = Settings.load()
    return {"detect": cmd_detect, "import": cmd_import, "mods": cmd_mods, "import-mod": cmd_import_mod,
            "play": cmd_play, "hd": cmd_hd, "gui": lambda a, s: main([])}[a.cmd](a, s)


__all__ = ["main", "veraconfig"]
