"""RetroArch per-game override writer (docs/RESEARCH.md section 2).

Override path: ``<retroarch>/config/<core library_name>/<launched file stem>.cfg``.
We write into every installed core folder that can run the system, so whichever core a
frontend launches picks the bezel up. Every overlay layout key is set explicitly because
EmuDeck's content-directory overrides (e.g. ``config/Beetle PSX HW/psx.cfg``) set overlay
scale/aspect values that would otherwise bleed through.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

from .. import geometry
from ..paths import RetroArchPaths
from ..systems import System
from .base import PlannedOp, WriteContext

# .so basename (without _libretro.so) -> library_name; used when .info files are missing.
# Verified against libretro-core-info (docs/RESEARCH.md).
KNOWN_CORES = {
    "mednafen_psx_hw": "Beetle PSX HW", "mednafen_psx": "Beetle PSX", "swanstation": "SwanStation",
    "pcsx_rearmed": "PCSX-ReARMed", "snes9x": "Snes9x", "bsnes": "bsnes", "bsnes_hd_beta": "bsnes-hd beta",
    "mesen-s": "Mesen-S", "mgba": "mGBA", "gambatte": "Gambatte", "gearboy": "Gearboy", "sameboy": "SameBoy",
    "genesis_plus_gx": "Genesis Plus GX", "genesis_plus_gx_wide": "Genesis Plus GX Wide",
    "picodrive": "PicoDrive", "blastem": "BlastEm", "nestopia": "Nestopia", "fceumm": "FCEUmm", "mesen": "Mesen",
    "mupen64plus_next": "Mupen64Plus-Next", "parallel_n64": "ParaLLEl N64", "flycast": "Flycast",
    "mednafen_pce": "Beetle PCE", "mednafen_pce_fast": "Beetle PCE Fast",
    "mednafen_supergrafx": "Beetle SuperGrafx", "mednafen_saturn": "Beetle Saturn", "kronos": "Kronos",
    "yabasanshiro": "YabaSanshiro", "mednafen_ngp": "Beetle NeoPop", "mednafen_wswan": "Beetle WonderSwan",
    "mednafen_vb": "Beetle VB", "mednafen_lynx": "Beetle Lynx", "handy": "Handy", "stella": "Stella",
    "stella2014": "Stella 2014", "a5200": "a5200", "atari800": "Atari800", "prosystem": "ProSystem",
    "virtualjaguar": "Virtual Jaguar", "gearsystem": "Gearsystem", "bluemsx": "blueMSX",
    "fbneo": "FinalBurn Neo", "mame2003_plus": "MAME 2003-Plus", "mame": "MAME", "melonds": "melonDS",
    "melondsds": "melonDS DS", "desmume": "DeSmuME", "opera": "Opera", "ppsspp": "PPSSPP", "puae": "PUAE",
    "vice_x64": "VICE x64", "vice_x64sc": "VICE x64sc", "o2em": "O2EM", "freeintv": "FreeIntv", "px68k": "PX68k",
    "fuse": "Fuse", "81": "81", "hatari": "Hatari", "cap32": "Caprice32", "vecx": "vecx", "gpsp": "gpSP",
    "vbam": "VBA-M", "vba_next": "VBA Next", "mednafen_gba": "Beetle GBA", "quicknes": "QuickNES",
    "smsplus": "SMS Plus GX", "fbalpha2012": "FB Alpha 2012", "mame2010": "MAME 2010",
    "dolphin": "dolphin-emu", "ishiiruka": "Ishiiruka",
}

# Cores whose .info "corename" differs from the library_name they report at runtime (which is what
# RetroArch names the override folder after). Every name listed is written.
RUNTIME_ALIASES = {
    "Dolphin": ("dolphin-emu", "Dolphin"),
    "dolphin-emu": ("dolphin-emu", "Dolphin"),
}

COMMON = {
    "input_overlay_enable": "true",
    "input_overlay_opacity": "1.000000",
    "input_overlay_hide_in_menu": "true",
    "input_overlay_auto_scale": "false",
    "input_overlay_x_separation_landscape": "0.000000",
    "input_overlay_y_separation_landscape": "0.000000",
    "video_scale_integer": "false",
}
# Keys an override might carry from the *other* fit mode; cleared so modes can be switched.
EXACT_ONLY = ("custom_viewport_x", "custom_viewport_y", "custom_viewport_width", "custom_viewport_height")
ADAPTIVE_ONLY = ("video_aspect_ratio",)


def installed_cores(ra: RetroArchPaths) -> set[str] | None:
    """library_names of installed cores, or None if no cores could be found anywhere
    (then overrides are written for every core that supports the system)."""
    out = set()
    for d in ra.core_dirs:
        try:
            sos = list(d.glob("*_libretro.so"))
        except OSError:
            continue
        for so in sos:
            base = so.name[: -len("_libretro.so")]
            name = None
            for info in (ra.info_dir / f"{base}_libretro.info", so.with_suffix(".info")):
                try:
                    m = re.search(r'^\s*corename\s*=\s*"([^"]+)"', info.read_text(errors="replace"), re.M)
                    name = m.group(1) if m else None
                except OSError:
                    continue
                if name:
                    break
            name = name or KNOWN_CORES.get(base, base)
            out.update(RUNTIME_ALIASES.get(name, (name,)))
    return out or None


def target_cores(system: System, installed: set[str] | None, only: list[str] | None = None) -> list[str]:
    cores = list(system.cores)
    if only:
        cores = [c for c in cores if c in only] or list(only)
    if installed is None:
        return cores
    return [c for c in cores if c in installed]


def overlay_cfg_text(png_name: str) -> str:
    return (f'overlays = 1\n\noverlay0_overlay = "{png_name}"\n\n'
            f"overlay0_full_screen = true\n\noverlay0_descs = 0\n")


def override_values(overlay_cfg: Path, hole: geometry.Hole, ctx: WriteContext) -> dict[str, str | None]:
    vals: dict[str, str | None] = dict(COMMON)
    vals["input_overlay"] = str(overlay_cfg)
    if ctx.fit_mode == "exact":
        vals.update(geometry.retroarch_exact(hole, ctx.resolution))
        vals["input_overlay_aspect_adjust_landscape"] = "0.000000"
        for k in ADAPTIVE_ONLY:
            vals[k] = None
    else:
        vals.update(geometry.retroarch_adaptive(hole, ctx.screen_aspect))
        for k in EXACT_ONLY:
            vals[k] = None
    return vals


def plan_game(ra: RetroArchPaths, cores: list[str], game_key: str,
              per_stem: list[tuple[str, Path, geometry.Hole]], ctx: WriteContext) -> list[PlannedOp]:
    """``per_stem``: (launched file stem, overlay .cfg path, hole) for each launch name."""
    ops = []
    for stem, overlay_cfg, hole in per_stem:
        vals = override_values(overlay_cfg, hole, ctx)
        for core in cores:
            ops.append(PlannedOp(ra.overrides_dir / core / f"{stem}.cfg", "ra-cfg", game_key, "retroarch",
                                 values=vals, note=core))
    return ops


def core_options_snapshot(ra: RetroArchPaths, core: str, prefix: str) -> str:
    """The core's current options (per-core .opt if present, else the global core options file),
    used to seed a per-game .opt: RetroArch uses a game's .opt *instead of* the normal options, so a
    file with only our key would reset every other option of that core for that game."""
    from ..cfgfile import ra_parse
    from ..paths import read_cfg_value
    sources = [ra.overrides_dir / core / f"{core}.opt"]
    cop = read_cfg_value(ra.config_file, "core_options_path")
    if cop and cop not in ("default", ""):
        sources.append(Path(os.path.expanduser(cop)))
    sources.append(ra.root / "retroarch-core-options.cfg")
    for src in sources:
        try:
            vals = ra_parse(src.read_text(errors="replace"))
        except OSError:
            continue
        lines = [f'{k} = "{v}"' for k, v in vals.items() if k.startswith(prefix)]
        if lines:
            return "\n".join(lines) + "\n"
    return ""


def plan_core_options(ra: RetroArchPaths, cores: list[str], game_key: str, stems: list[str],
                      options: dict[str, str], prefix: str) -> list[PlannedOp]:
    """Per-game core options (``config/<core>/<rom>.opt``), seeded from the current options."""
    ops = []
    for core in cores:
        seed = core_options_snapshot(ra, core, prefix)
        for stem in stems:
            ops.append(PlannedOp(ra.overrides_dir / core / f"{stem}.opt", "ra-cfg", game_key, "retroarch",
                                 values=dict(options), text=seed, note=f"{core} options"))
    return ops


def check_config(ra: RetroArchPaths) -> list[str]:
    """Warnings about global settings that would stop overrides from working."""
    from ..cfgfile import ra_parse
    try:
        cfg = ra_parse(ra.config_file.read_text(errors="replace"))
    except OSError:
        return ["RetroArch config not readable"]
    warn = []
    if cfg.get("auto_overrides_enable", "true") != "true":
        warn.append("RetroArch has 'Load Override Files Automatically' (auto_overrides_enable) turned off; "
                    "per-game bezels won't load until it is enabled.")
    return warn
