"""Command line interface.

  bezel-builder detect                 show detected paths
  bezel-builder scan                   list systems and games
  bezel-builder match [--system psx]   show the bezel chosen for each game
  bezel-builder apply --dry-run        print every file that would be written
  bezel-builder apply                  write configs (backed up + recorded in the manifest)
  bezel-builder undo                   revert everything Bezel Builder ever wrote
  bezel-builder status                 what is currently installed
  bezel-builder update                 refresh bezel indexes and DuckStation's game database
  bezel-builder gui                    launch the desktop app
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

from . import __version__, paths
from .config import Settings
from .engine import Engine

COLORS = {"exact": "32", "normalized": "36", "fuzzy": "33", "fallback": "35", "none": "31"}


def _c(text: str, code: str) -> str:
    return f"\033[{code}m{text}\033[0m" if sys.stdout.isatty() else text


def _progress(done: int, total: int, msg: str) -> None:
    if sys.stderr.isatty() and total:
        sys.stderr.write(f"\r\033[K{msg} {done}/{total}")
        if done >= total:
            sys.stderr.write("\r\033[K")
        sys.stderr.flush()


def _engine(a) -> Engine:
    s = Settings.load()
    if a.roms:
        s.rom_root = a.roms
    if getattr(a, "retroarch", None):
        s.retroarch_root = a.retroarch
    if getattr(a, "duckstation", None):
        s.duckstation_root = a.duckstation
    if getattr(a, "style", None):
        s.style = a.style
    if getattr(a, "fit", None):
        s.fit_mode = a.fit
    if getattr(a, "resolution", None):
        s.resolution = a.resolution
    if getattr(a, "no_retroarch", False):
        s.enable_retroarch = False
    if getattr(a, "no_duckstation", False):
        s.enable_duckstation = False
    return Engine(s, offline=a.offline)


def _filter_games(eng: Engine, a):
    games = eng.games
    if getattr(a, "system", None):
        want = {x.lower() for x in a.system}
        games = [g for g in games if g.system.key in want or g.system.bezel_system.lower() in want]
    return games


def cmd_detect(a) -> int:
    eng = _engine(a)
    print(f"ROM root:     {eng.rom_root or 'not found'}")
    ra = eng.retroarch
    print(f"RetroArch:    {ra.root if ra else 'not found'}{' (flatpak)' if ra and ra.flatpak else ''}")
    if ra:
        from .writers.retroarch import installed_cores
        cores = installed_cores(ra)
        print(f"  cores:      {', '.join(sorted(cores)) if cores else 'none detected'}")
    ds = eng.duckstation
    print(f"DuckStation:  {ds.root if ds else 'not found'}{f' ({ds.kind})' if ds else ''}")
    if ds:
        print(f"  gamesettings: {ds.gamesettings_dir}")
    print(f"Bezel store:  {eng.store_root}")
    print(f"App data:     {eng.data_root}")
    from .identify import chd
    print(f"CHD reading:  {'libchdr available' if chd.available() else 'libchdr not found (CHD serials via DuckStation cache / filename only)'}")
    return 0


def cmd_scan(a) -> int:
    eng = _engine(a)
    eng.scan()
    if a.identify:
        eng.identify(_progress)
    for sc in eng.scans:
        print(_c(f"{sc.system.name} [{sc.system.key}]  {len(sc.games)} games  ({sc.folder})", "1"))
        if a.verbose:
            for g in sc.games:
                extra = f"  discs={len(g.discs)}" if g.is_multidisc else ""
                ser = f"  serial={g.serial} ({g.serial_source})" if g.serial else ""
                print(f"   {g.path.name}{extra}{ser}")
    print(f"\n{sum(len(s.games) for s in eng.scans)} games in {len(eng.scans)} systems")
    return 0


def _prepare(a) -> Engine:
    eng = _engine(a)
    eng.scan()
    eng.identify(_progress)
    games = _filter_games(eng, a)
    for g in games:
        eng.match_game(g)
    return eng


def cmd_match(a) -> int:
    eng = _prepare(a)
    games = _filter_games(eng, a)
    cats = Counter()
    for g in games:
        m = eng.matches[g.key]
        cats[m.category] += 1
        if a.low_only and m.score >= eng.settings.low_confidence_below and m.category != "none":
            continue
        label = _c(f"{m.status:10}", COLORS[m.category])
        target = m.entry.name if m.entry else "-"
        print(f"{label} {m.score:3}  {g.system.key:8} {g.display_title}  →  {target}")
    print("\n" + "  ".join(_c(f"{k}: {cats[k]}", COLORS[k]) for k in COLORS))
    return 0


def cmd_apply(a) -> int:
    eng = _prepare(a)
    games = _filter_games(eng, a)
    plan = eng.plan(_progress, games)
    for w in plan.warnings:
        print(_c(f"warning: {w}", "33"))
    if a.dry_run:
        by = Counter()
        for op in plan.ops:
            st = eng.op_status(op)
            by[st] += 1
            if st != "unchanged" or a.verbose:
                print(f"{st:17} {op.describe()}")
                if a.verbose and op.values:
                    for k, v in op.values.items():
                        print(f"{'':19}{k} = {'(removed)' if v is None else v}")
        for p in plan.stale:
            print(f"{'revert':17} {p}")
        print(f"\nDry run: {len(plan.ops)} files planned ({', '.join(f'{k} {v}' for k, v in by.items())}), "
              f"{len(plan.stale)} to revert, {len(plan.skipped)} games skipped. Nothing was written.")
        return 0
    counts = eng.apply(plan, _progress)
    for e in getattr(eng, "last_errors", [])[:20]:
        print(_c(f"error: {e}", "31"))
    print(f"Done: {counts['written']} written, {counts['unchanged']} unchanged, {counts['removed']} reverted, "
          f"{counts['errors']} errors. Manifest: {eng.manifest.path}")
    print("Undo everything any time with:  bezel-builder undo")
    return 1 if counts["errors"] else 0


def cmd_undo(a) -> int:
    eng = _engine(a)
    n = len(eng.manifest.files)
    if not n:
        print("Nothing to undo.")
        return 0
    if not a.yes:
        if not sys.stdin.isatty():
            print("Refusing to undo without --yes when not interactive.")
            return 2
        if input(f"Revert {n} files written by Bezel Builder? [y/N] ").strip().lower() != "y":
            return 1
    rep = eng.undo_all()
    print("Undo complete: " + rep.summary())
    for e in rep.errors:
        print(_c(f"error: {e}", "31"))
    return 1 if rep.errors else 0


def cmd_status(a) -> int:
    eng = _engine(a)
    recs = eng.manifest.files.values()
    kinds = Counter(r.kind for r in recs)
    print(f"Managed files: {len(eng.manifest.files)}  " + ", ".join(f"{k}: {v}" for k, v in sorted(kinds.items())))
    print(f"Pre-existing files backed up: {sum(1 for r in recs if r.backup)}")
    for r in eng.manifest.runs[-5:]:
        print("  " + ", ".join(f"{k}={v}" for k, v in r.items()))
    return 0


def cmd_update(a) -> int:
    eng = _engine(a)
    from .identify import gamedb
    systems = sorted({s.bezel_system for s in (sc.system for sc in eng.scan())}) if eng.rom_root else []
    if a.all_systems or not systems:
        from .systems import all_bezel_systems
        systems = all_bezel_systems()
    for sys_name in systems:
        try:
            idx = eng.source.refresh(sys_name)
            print(f"index {idx.repo}: {len(idx.games)} bezels")
        except Exception as e:  # noqa: BLE001
            print(_c(f"index {sys_name}: {e}", "33"))
    try:
        db = gamedb.update(eng.cache_root / "duckstation")
        print(f"DuckStation game database: {len(db)} entries")
    except Exception as e:  # noqa: BLE001
        print(_c(f"gamedb: {e}", "33"))
    return 0


def cmd_self_update(a) -> int:
    from . import updater
    rel = updater.check()
    if not rel:
        print(f"Bezel Builder {__version__} is the latest version.")
        return 0
    print(f"Bezel Builder {rel.version} is available (you have {__version__}).")
    if a.check:
        return 0
    if updater.running_appimage() is None:
        print(f"Not running as an AppImage. Download it from {rel.page} or update with git.")
        return 1

    def prog(d, t):
        if sys.stderr.isatty() and t:
            sys.stderr.write(f"\r\033[KDownloading {d // 1048576}/{t // 1048576} MB")
    path = updater.download_and_install(rel, progress=prog)
    if sys.stderr.isatty():
        sys.stderr.write("\r\033[K")
    print(f"Updated {path} to {rel.version}.")
    return 0


def cmd_gui(a) -> int:
    from .gui.app import main as gui_main
    return gui_main([])


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="bezel-builder", description="Per-game bezels for RetroArch and DuckStation.")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--roms", help="ROM root folder (default: auto-detect, e.g. ~/Emulation/roms)")
    common.add_argument("--retroarch", help="RetroArch config folder (default: auto-detect)")
    common.add_argument("--duckstation", help="DuckStation data folder (default: auto-detect)")
    common.add_argument("--offline", action="store_true", help="never touch the network; use cached data only")
    sel = argparse.ArgumentParser(add_help=False)
    sel.add_argument("--system", nargs="*", help="limit to these systems (e.g. psx snes)")
    opts = argparse.ArgumentParser(add_help=False)
    opts.add_argument("--style", choices=["theme", "sa"], help="Bezel Project art style")
    opts.add_argument("--fit", choices=["adaptive", "exact"], help="RetroArch fit mode")
    opts.add_argument("--resolution", help="for --fit exact: 1080p, 1440p, 4k or WxH")
    opts.add_argument("--no-retroarch", action="store_true")
    opts.add_argument("--no-duckstation", action="store_true")

    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("detect", parents=[common], help="show detected paths").set_defaults(fn=cmd_detect)
    p = sub.add_parser("scan", parents=[common], help="list systems and games")
    p.add_argument("-v", "--verbose", action="store_true")
    p.add_argument("--identify", action="store_true", help="also read PS1 disc serials")
    p.set_defaults(fn=cmd_scan)
    p = sub.add_parser("match", parents=[common, sel, opts], help="show matches")
    p.add_argument("--low-only", action="store_true", help="only low-confidence and unmatched games")
    p.set_defaults(fn=cmd_match)
    p = sub.add_parser("apply", parents=[common, sel, opts], help="write configs")
    p.add_argument("-n", "--dry-run", action="store_true", help="print what would be written, write nothing")
    p.add_argument("-v", "--verbose", action="store_true")
    p.set_defaults(fn=cmd_apply)
    p = sub.add_parser("undo", parents=[common], help="revert everything")
    p.add_argument("-y", "--yes", action="store_true")
    p.set_defaults(fn=cmd_undo)
    sub.add_parser("status", parents=[common], help="show what is installed").set_defaults(fn=cmd_status)
    p = sub.add_parser("update", parents=[common], help="refresh bezel indexes + DuckStation gamedb")
    p.add_argument("--all-systems", action="store_true")
    p.set_defaults(fn=cmd_update)
    p = sub.add_parser("self-update", help="update the AppImage to the latest release")
    p.add_argument("--check", action="store_true", help="only check, don't install")
    p.set_defaults(fn=cmd_self_update)
    sub.add_parser("gui", help="launch the desktop app").set_defaults(fn=cmd_gui)
    return ap


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if not argv:                      # no arguments (e.g. double-clicked AppImage): open the GUI
        argv = ["gui"]
    a = build_parser().parse_args(argv)
    try:
        return a.fn(a)
    except (FileNotFoundError, paths.UnsafePathError) as e:
        print(_c(f"error: {e}", "31"), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
