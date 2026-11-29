"""Orchestration: scan -> identify -> match -> plan -> apply / undo.

Used by both the CLI and the GUI. Nothing outside the user's home is ever written,
and ROM folders are only read.
"""
from __future__ import annotations

import os
import shutil
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import geometry, matcher, paths
from .cfgfile import ini_get_section, ra_parse
from .config import Settings
from .identify import dscache
from .identify import gamedb as gamedb_mod
from .identify import ps1
from .manifest import Manifest, sha256
from .scanner import Game, SystemScan, _disc_number, scan
from .sources import BezelEntry
from .sources.bezelproject import BezelProjectSource, file_entry
from .sources.index import STYLES
from .writers import duckstation as dsw
from .writers import retroarch as raw
from .writers.base import PlannedOp, WriteContext

Progress = Callable[[int, int, str], None]


def _noop(done: int, total: int, msg: str) -> None:
    pass


@dataclass
class Plan:
    ops: list[PlannedOp] = field(default_factory=list)
    stale: list[str] = field(default_factory=list)    # managed files no longer wanted
    warnings: list[str] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)  # game key -> reason

    def files(self) -> list[PlannedOp]:
        return self.ops


class Engine:
    def __init__(self, settings: Settings | None = None, *, data_root: Path | None = None,
                 offline: bool = False, sources: dict | None = None, gamedb=None,
                 rom_root: Path | None = None, retroarch: paths.RetroArchPaths | None = None,
                 duckstation: paths.DuckStationPaths | None = None):
        self.settings = settings or Settings.load()
        self.data_root = data_root or paths.data_dir()
        self.cache_root = self.data_root / "cache"
        self.offline = offline
        self.manifest = Manifest(self.data_root)
        self.holes = geometry.HoleCache(self.cache_root / "holes.json")
        self.sources = sources or {st: BezelProjectSource(st, self.cache_root, offline) for st in STYLES}
        self._gamedb = gamedb
        self._gamedb_tried = gamedb is not None
        self._indexes: dict[tuple[str, str], matcher.SystemIndex | None] = {}
        self._lock = threading.Lock()
        self.rom_root = rom_root
        self.retroarch = retroarch
        self.duckstation = duckstation
        self.scans: list[SystemScan] = []
        self.matches: dict[str, matcher.Match] = {}
        self.detect()

    # ------------------------------------------------------------ detection
    def detect(self) -> None:
        s = self.settings
        if self.rom_root is None:
            if s.rom_root:
                self.rom_root = Path(os.path.expanduser(s.rom_root))
            else:
                roots = paths.detect_rom_roots()
                self.rom_root = roots[0] if roots else None
        if self.retroarch is None:
            if s.retroarch_root:
                r = Path(os.path.expanduser(s.retroarch_root))
                self.retroarch = paths.RetroArchPaths(r, ".var/app" in str(r))
            else:
                self.retroarch = paths.detect_retroarch(self.rom_root)
        if self.duckstation is None:
            if s.duckstation_root:
                r = Path(os.path.expanduser(s.duckstation_root))
                self.duckstation = paths.DuckStationPaths(r, "flatpak" if ".var/app" in str(r) else "appimage")
            else:
                self.duckstation = paths.detect_duckstation(self.rom_root)

    @property
    def source(self):
        return self.sources[self.settings.style]

    @property
    def store_root(self) -> Path:
        """Where bezel images + overlay descriptors are installed for the emulators to read."""
        if self.retroarch and self.settings.enable_retroarch:
            return self.retroarch.overlays_dir / "bezel-builder"
        return self.data_root / "overlays"

    def gamedb(self):
        if not self._gamedb_tried:
            self._gamedb_tried = True
            try:
                self._gamedb = gamedb_mod.load(download=not self.offline,
                                               directory=self.cache_root / "duckstation")
            except Exception:  # noqa: BLE001 - network failure just disables serial naming
                self._gamedb = None
        return self._gamedb

    # ------------------------------------------------------------ scanning
    def scan(self) -> list[SystemScan]:
        if not self.rom_root or not self.rom_root.is_dir():
            raise FileNotFoundError("ROM folder not found; set it in settings (--roms)")
        self.scans = scan(self.rom_root, set(self.settings.disabled_systems))
        return self.scans

    @property
    def games(self) -> list[Game]:
        return [g for s in self.scans for g in s.games]

    def identify(self, progress: Progress = _noop) -> None:
        """Find PS1 serials (needed for DuckStation and exact naming)."""
        ps = [g for g in self.games if g.system.duckstation]
        if not ps:
            return
        cache = {}
        if self.duckstation:
            cache = dscache.read(self.duckstation.cache_dir / "gamelist.cache")
        db = self.gamedb()
        for i, g in enumerate(ps):
            progress(i, len(ps), f"Identifying {g.display_title}")
            if g.serial is None:
                g.serial, g.serial_source = ps1.identify(g.path, cache, db)
        progress(len(ps), len(ps), "Identified")

    # ------------------------------------------------------------ matching
    def system_index(self, source_id: str, system: str) -> matcher.SystemIndex | None:
        key = (source_id, system)
        with self._lock:
            if key not in self._indexes:
                src = self.sources.get(source_id)
                if src is None or not src.has_system(system):
                    self._indexes[key] = None
                else:
                    self._indexes[key] = matcher.SystemIndex(src.entries(system), src.system_fallbacks(system))
            return self._indexes[key]

    def serial_name(self, g: Game) -> str | None:
        db = self.gamedb() if g.serial else None
        return db.save_name(g.serial) if db and g.serial else None

    def match_game(self, g: Game) -> matcher.Match:
        st = self.settings
        idx = self.system_index(st.style, g.system.bezel_system)
        m = matcher.match_title(g.title, idx, serial_name=self.serial_name(g),
                                min_fuzzy=st.min_fuzzy_score, fallback=st.fallback == "system")
        # Same-name bezels in the other art style(s) are offered as alternatives.
        for other in self.sources:
            if other == st.style:
                continue
            oidx = self.system_index(other, g.system.bezel_system)
            if oidx and m.entry and not m.entry.is_system:
                e = oidx.by_lower.get(m.entry.name.lower())
                if e:
                    m.alternatives.insert(0, (e, m.score))
        if g.system.key in st.no_bezel_systems:   # system switched off (a game's own choice still wins)
            m = matcher.Match(matcher.NONE, 0, None, m.alternatives,
                              note=f"bezels turned off for {g.system.name}", deliberate=True)
        choice = st.choices.get(g.key)
        if choice:
            chosen = self.entry_from_choice(choice, g)
            if choice.get("type") == "none":
                m = matcher.Match(matcher.NONE, 0, None, m.alternatives, note="no bezel (your choice)",
                                  deliberate=True)
            elif chosen:
                m = matcher.Match(matcher.MANUAL, 100, chosen, m.alternatives, note="chosen by you")
        self.matches[g.key] = m
        return m

    def match_all(self, progress: Progress = _noop) -> dict[str, matcher.Match]:
        games = self.games
        for i, g in enumerate(games):
            if i % 25 == 0:
                progress(i, len(games), f"Matching {g.system.name}")
            self.match_game(g)
        progress(len(games), len(games), "Matched")
        return self.matches

    # ------------------------------------------------------------ choices
    def entry_from_choice(self, choice: dict, g: Game) -> BezelEntry | None:
        t = choice.get("type")
        if t == "file":
            p = Path(choice["path"])
            return file_entry(p, g.system.bezel_system) if p.is_file() else None
        if t == "bezel":
            idx = self.system_index(choice.get("source", self.settings.style), g.system.bezel_system)
            if idx:
                for e in idx.entries + idx.fallbacks:
                    if e.path == choice.get("path"):
                        return e
        return None

    def set_choice_many(self, games, none: bool) -> None:
        """Bulk: 'no bezel' (none=True) or back to the automatic match (none=False)."""
        for g in games:
            self.set_choice(g, None, none=none)

    def set_system_bezels(self, system_key: str, enabled: bool) -> list[Game]:
        """Turn bezels off/on for a whole system. Returns the affected games (re-matched)."""
        lst = self.settings.no_bezel_systems
        if enabled and system_key in lst:
            lst.remove(system_key)
        elif not enabled and system_key not in lst:
            lst.append(system_key)
        affected = [g for g in self.games if g.system.key == system_key]
        for g in affected:
            self.match_game(g)
        return affected

    def set_choice(self, g: Game, entry: BezelEntry | None, none: bool = False) -> None:
        if none:
            self.settings.choices[g.key] = {"type": "none"}
        elif entry is None:
            self.settings.choices.pop(g.key, None)
        elif entry.source == "file":
            self.settings.choices[g.key] = {"type": "file", "path": entry.path}
        else:
            self.settings.choices[g.key] = {"type": "bezel", "source": entry.source, "path": entry.path,
                                            "name": entry.name}
        self.match_game(g)

    # ------------------------------------------------------------ images
    def local_image(self, entry: BezelEntry, download: bool = True) -> Path | None:
        if entry.source == "file":
            p = Path(entry.path)
            return p if p.is_file() else None
        src = self.sources.get(entry.source)
        if src is None:
            return None
        p = src.cached_path(entry)
        if p or not download:
            return p
        return src.fetch(entry)

    def store_paths(self, entry: BezelEntry, root: Path | None = None) -> tuple[Path, Path]:
        """(png, overlay cfg) inside the install store for a bezel."""
        root = root or self.store_root
        safe = "".join("_" if c in '\\/:*?"<>|' else c for c in entry.name)
        if entry.source == "file":
            h = sha256(Path(entry.path).read_bytes())[:8]
            d = root / "custom" / entry.system
            safe = f"{safe}-{h}"
        else:
            d = root / entry.source / entry.system
        return d / f"{safe}.png", d / f"{safe}.cfg"

    # ------------------------------------------------------------ planning
    def context(self, detected_res: tuple[int, int] | None = None) -> WriteContext:
        known = self.settings.resolution != "auto" or detected_res is not None
        return WriteContext(fit_mode=self.settings.fit_mode,
                            resolution=self.settings.resolution_px(detected_res), resolution_known=known)

    def plan(self, progress: Progress = _noop, games: list[Game] | None = None,
             detected_res: tuple[int, int] | None = None) -> Plan:
        st = self.settings
        plan = Plan()
        ctx = self.context(detected_res)
        games = games if games is not None else self.games
        use_ra = bool(self.retroarch and st.enable_retroarch)
        use_ds = bool(self.duckstation and st.enable_duckstation)
        if st.enable_retroarch and not self.retroarch:
            plan.warnings.append("RetroArch config folder not found; skipping RetroArch.")
        if use_ra:
            plan.warnings += raw.check_config(self.retroarch)
        if use_ds:
            plan.warnings += dsw.check_config(self.duckstation)
        installed = raw.installed_cores(self.retroarch) if use_ra else None
        if use_ra and installed is None:
            plan.warnings.append(
                f"No RetroArch cores found (looked in {self.retroarch.cores_dir}). Writing overrides for every "
                "core that supports each system; the ones you don't use are simply ignored by RetroArch.")

        # Resolve every game's bezels first, then download what's missing in parallel.
        wanted: list[tuple[Game, list[tuple[str, BezelEntry]]]] = []
        for g in games:
            m = self.matches.get(g.key) or self.match_game(g)
            if m.entry is None:
                plan.skipped[g.key] = m.note or "no bezel"
                continue
            idx = self.system_index(m.entry.source, g.system.bezel_system) if m.entry.source in self.sources else None
            per_stem = []
            for stem in g.launch_stems:
                e = m.entry
                n = _disc_number(Path(stem))[0]
                if idx and n and not e.is_system and m.status != matcher.MANUAL:
                    e = idx.disc_variant(e, n)
                per_stem.append((stem, e))
            wanted.append((g, per_stem))

        need = {e.key: e for _, ps in wanted for _, e in ps}
        local: dict[str, Path | None] = {}

        def fetch(e: BezelEntry):
            try:
                return e.key, self.local_image(e, download=not self.offline)
            except Exception as ex:  # noqa: BLE001
                plan.warnings.append(f"could not get bezel '{e.name}': {ex}")
                return e.key, None

        done = 0
        with ThreadPoolExecutor(8) as pool:
            for k, p in pool.map(fetch, need.values()):
                local[k] = p
                done += 1
                if done % 5 == 0 or done == len(need):
                    progress(done, len(need), "Fetching bezels")

        seen_assets: set[Path] = set()
        ds_store = (self.duckstation.root / "bezel-builder") if (use_ds and not self.duckstation.can_read_home) else None
        for i, (g, per_stem) in enumerate(wanted):
            if i % 25 == 0:
                progress(i, len(wanted), "Planning")
            cores = raw.target_cores(g.system, installed, st.core_filter.get(g.system.key)) if use_ra else []
            ds_serial = None
            if use_ds and g.system.duckstation:
                if g.serial:
                    db = self.gamedb()
                    ds_serial = db.disc_set_first(g.serial) if db else g.serial
                else:
                    plan.warnings.append(f"DuckStation: no disc serial for '{g.display_title}', skipped")
            if not cores and not ds_serial:
                plan.skipped[g.key] = ("no installed RetroArch core for this system" if use_ra
                                       else "no emulator to configure for this system")
                continue
            stems_ok = []
            for stem, e in per_stem:
                img = local.get(e.key)
                if img is None:
                    continue
                png, ocfg = self.store_paths(e)
                stems_ok.append((stem, e, png, ocfg, self.holes.get(img)))
            if not stems_ok:
                plan.skipped[g.key] = "bezel image couldn't be downloaded"
                continue
            # Shared assets: installed once, only for games that actually get a config.
            for _, e, png, ocfg, _ in (stems_ok if cores else stems_ok[:1]):
                if png not in seen_assets:
                    seen_assets.add(png)
                    plan.ops.append(PlannedOp(png, "image", g.key, src=local[e.key]))
                    plan.ops.append(PlannedOp(ocfg, "overlay-cfg", g.key, text=raw.overlay_cfg_text(png.name)))
            if cores:
                plan.ops += raw.plan_game(self.retroarch, cores, g.key,
                                          [(s, oc, h) for s, _, _, oc, h in stems_ok], ctx)
                copts = g.system.extra.get("core_options")
                if copts and getattr(st, g.system.extra.get("core_options_setting", ""), False):
                    plan.ops += raw.plan_core_options(self.retroarch, cores, g.key, [s for s, *_ in stems_ok],
                                                      copts, g.system.extra.get("core_option_prefix", ""))
            if ds_serial:
                _, e, png, _, hole = stems_ok[0]
                if ds_store is not None:
                    dpng = self.store_paths(e, ds_store)[0]
                    if dpng not in seen_assets:
                        seen_assets.add(dpng)
                        plan.ops.append(PlannedOp(dpng, "image", g.key, src=local[e.key]))
                    png = dpng
                plan.ops.append(dsw.plan_game(self.duckstation, ds_serial, g.key, png, hole))
        self.holes.save()

        # Files we manage that this plan no longer produces, for the games being planned.
        planned_paths = {str(paths.ensure_in_home(op.path)) for op in plan.ops}
        keys = {g.key for g in games}
        for p, rec in self.manifest.files.items():
            if rec.game in keys and p not in planned_paths and rec.kind in ("ra-cfg", "ini"):
                plan.stale.append(p)
        progress(len(wanted), len(wanted), "Planned")
        self._write_plan_log(plan, games)
        return plan

    def _write_plan_log(self, plan: Plan, games) -> None:
        """~/.local/share/bezel-builder/last-apply.log: what was planned and why games were skipped."""
        from collections import Counter

        from . import __version__
        try:
            lines = [f"Bezel Builder {__version__}", f"ROM root: {self.rom_root}",
                     f"RetroArch: {self.retroarch.root if self.retroarch else 'not found'}"
                     + (f" (cores: {self.retroarch.cores_dir})" if self.retroarch else ""),
                     f"DuckStation: {self.duckstation.root if self.duckstation else 'not found'}",
                     f"Settings: retroarch={self.settings.enable_retroarch} duckstation={self.settings.enable_duckstation}"
                     f" style={self.settings.style} fit={self.settings.fit_mode}",
                     f"Games planned: {len(games)}  file operations: {len(plan.ops)}  to revert: {len(plan.stale)}",
                     "", "Skipped (reason: count):"]
            lines += [f"  {why}: {n}" for why, n in Counter(plan.skipped.values()).most_common()]
            lines += ["", "Warnings:"] + [f"  {w}" for w in plan.warnings]
            lines += ["", "Skipped games:"] + [f"  {k}: {why}" for k, why in sorted(plan.skipped.items())]
            lines += ["", "Operations:"] + [f"  {self.op_status(op):16} {op.path}" for op in plan.ops]
            self.data_root.mkdir(parents=True, exist_ok=True)
            (self.data_root / "last-apply.log").write_text("\n".join(lines) + "\n")
        except OSError:
            pass

    # ------------------------------------------------------------ describing
    def op_status(self, op: PlannedOp) -> str:
        """create | update | unchanged | overwrite-backup (pre-existing file not ours yet)."""
        p = op.path
        if not p.exists():
            return "create"
        managed = self.manifest.is_managed(p)
        if op.kind == "image":
            same = op.src and p.stat().st_size == op.src.stat().st_size
            return "unchanged" if same and managed else ("update" if managed else "backup+overwrite")
        if op.kind == "overlay-cfg":
            return "unchanged" if p.read_text(errors="replace") == op.text else (
                "update" if managed else "backup+overwrite")
        text = p.read_text(errors="replace")
        cur = ini_get_section(text, op.section) if op.kind == "ini" else ra_parse(text)
        same = all(cur.get(k) == v if v is not None else k not in cur for k, v in op.values.items())
        if same:
            return "unchanged"
        return "update" if managed else "backup+merge"

    # ------------------------------------------------------------ applying
    def apply(self, plan: Plan, progress: Progress = _noop) -> dict[str, int]:
        from . import cfgfile
        counts = {"written": 0, "unchanged": 0, "removed": 0, "errors": 0}
        total = len(plan.ops) + len(plan.stale)
        errors: list[str] = []
        for i, op in enumerate(plan.ops):
            if i % 20 == 0:
                progress(i, total, "Writing")
            try:
                paths.ensure_in_home(op.path)
                if self.op_status(op) == "unchanged":
                    counts["unchanged"] += 1
                    # still make sure we know about it (e.g. after a manifest loss)
                    continue
                if op.kind == "image":
                    self._install_image(op)
                elif op.kind == "overlay-cfg":
                    self.manifest.write_bytes(op.path, op.text.encode(), "overlay-cfg", op.game)
                elif op.kind == "ra-cfg":
                    # new files can be seeded (per-game core options start from the current options)
                    text = op.path.read_text(errors="surrogateescape") if op.path.exists() else (op.text or "")
                    new, prev = cfgfile.ra_set(text, op.values)
                    self.manifest.write_bytes(op.path, new.encode(errors="surrogateescape"), "ra-cfg",
                                              op.game, prev)
                elif op.kind == "ini":
                    text = op.path.read_text(errors="surrogateescape") if op.path.exists() else ""
                    new, prev = cfgfile.ini_set(text, op.section, op.values)
                    self.manifest.write_bytes(op.path, new.encode(errors="surrogateescape"), "ini",
                                              op.game, prev, section=op.section)
                counts["written"] += 1
            except Exception as e:  # noqa: BLE001 - keep going, report at the end
                counts["errors"] += 1
                errors.append(f"{op.path}: {e}")
        if plan.stale:
            rep = self.manifest.undo(set(plan.stale))
            counts["removed"] = len(rep.deleted) + len(rep.restored) + len(rep.reverted_keys)
        self.manifest.log_run(action="apply", **counts)
        self.manifest.save()
        progress(total, total, "Done")
        self.last_errors = errors
        return counts

    def _install_image(self, op: PlannedOp) -> None:
        rec = self.manifest.track(op.path, "image", op.game)
        self.manifest._ensure_dir(op.path.parent)
        tmp = op.path.with_name(op.path.name + ".bbtmp")
        if tmp.exists():
            tmp.unlink()
        try:
            os.link(op.src, tmp)        # same filesystem: no extra disk space
        except OSError:
            shutil.copyfile(op.src, tmp)
        os.replace(tmp, op.path)
        rec.written_sha = sha256(op.path.read_bytes())

    def undo_all(self):
        return self.manifest.undo()
