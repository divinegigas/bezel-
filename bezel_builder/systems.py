"""System definitions.

Maps ROM folder names (the EmuDeck / ES-DE convention, e.g. ``~/Emulation/roms/psx``)
to Bezel Project system names and to the RetroArch cores that can run them.

Core names are the libretro ``corename`` / ``library_name`` values, verified against
libretro-core-info (see docs/RESEARCH.md section 2). RetroArch uses these as the
override folder name: ``config/<core name>/<rom>.cfg``.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# File types that are never ROMs, whatever folder they are in.
IGNORED_EXTENSIONS = {
    ".txt", ".nfo", ".xml", ".json", ".dat", ".db", ".ini", ".cfg", ".srm", ".sav",
    ".state", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".mp4", ".mkv", ".pdf",
    ".md", ".html", ".htm", ".log", ".sh", ".bat", ".exe", ".dll", ".so", ".lnk",
    ".sbi", ".ecm", ".sub", ".mds", ".tmp", ".part", ".bak", ".desktop",
}

ARCHIVES = (".zip", ".7z")
CD_EXTS = (".chd", ".cue", ".m3u", ".iso", ".pbp", ".ccd", ".toc", ".img", ".bin")


@dataclass(frozen=True)
class System:
    key: str                       # canonical id used internally, e.g. "psx"
    name: str                      # human name
    bezel_system: str              # Bezel Project <System>, e.g. "PSX"
    extensions: tuple[str, ...]    # lower-case, with dot
    cores: tuple[str, ...]         # RetroArch library names that run this system
    folders: tuple[str, ...] = ()  # ROM folder aliases (ES-DE / EmuDeck names)
    duckstation: bool = False      # standalone DuckStation supports it
    # Extensions that are secondary parts of another file (bin next to a cue, etc.).
    # They are only treated as games when no primary file references them.
    secondary: tuple[str, ...] = ()
    extra: dict = field(default_factory=dict, compare=False, hash=False)

    @property
    def all_folders(self) -> tuple[str, ...]:
        return (self.key, *self.folders)


DOLPHIN_NOTE = ("Bezels show when this game runs in RetroArch's Dolphin core. Standalone Dolphin can't display "
                "bezels. In RetroDECK / ES-DE choose \"Dolphin\" (RetroArch) as the emulator for this system.")


def _s(*a, **k) -> System:
    return System(*a, **k)


SYSTEMS: tuple[System, ...] = (
    _s("psx", "Sony PlayStation", "PSX", (".chd", ".cue", ".m3u", ".pbp", ".iso", ".img", ".bin", ".ccd", ".toc", ".exe", ".7z", ".zip"),
       ("Beetle PSX HW", "Beetle PSX", "SwanStation", "PCSX-ReARMed"), duckstation=True, secondary=(".bin", ".img")),
    _s("snes", "Super Nintendo", "SNES", (".sfc", ".smc", ".fig", ".swc", ".bs", ".st", ".zip", ".7z"),
       ("Snes9x", "bsnes", "bsnes-hd beta", "Mesen-S", "Snes9x 2010", "Snes9x 2005", "Snes9x 2005 Plus", "Snes9x 2002", "bsnes-mercury", "Beetle Supafaust"),
       folders=("snesna", "sneshd")),
    _s("sfc", "Super Famicom", "SFC", (".sfc", ".smc", ".fig", ".swc", ".zip", ".7z"),
       ("Snes9x", "bsnes", "bsnes-hd beta", "Mesen-S", "Snes9x 2010")),
    _s("nes", "Nintendo Entertainment System", "NES", (".nes", ".unf", ".unif", ".zip", ".7z"),
       ("Mesen", "Nestopia", "FCEUmm", "QuickNES")),
    _s("famicom", "Famicom", "Famicom", (".nes", ".zip", ".7z"), ("Mesen", "Nestopia", "FCEUmm")),
    _s("fds", "Famicom Disk System", "FDS", (".fds", ".zip", ".7z"), ("Mesen", "Nestopia", "FCEUmm")),
    _s("gb", "Game Boy", "GB", (".gb", ".zip", ".7z"), ("Gambatte", "SameBoy", "Gearboy", "mGBA", "TGB Dual")),
    _s("gbc", "Game Boy Color", "GBC", (".gbc", ".gb", ".zip", ".7z"), ("Gambatte", "SameBoy", "Gearboy", "mGBA", "TGB Dual")),
    _s("gba", "Game Boy Advance", "GBA", (".gba", ".zip", ".7z"), ("mGBA", "VBA-M", "gpSP", "Beetle GBA", "VBA Next", "Meteor")),
    _s("n64", "Nintendo 64", "N64", (".n64", ".z64", ".v64", ".zip", ".7z"), ("Mupen64Plus-Next", "ParaLLEl N64")),
    _s("nds", "Nintendo DS", "NDS", (".nds", ".zip", ".7z"), ("melonDS DS", "melonDS", "DeSmuME")),
    _s("virtualboy", "Virtual Boy", "Virtualboy", (".vb", ".zip", ".7z"), ("Beetle VB",)),
    # Dolphin's libretro core reports library_name "dolphin-emu" (libretro/dolphin Main.cpp); older builds and
    # The Bezel Project use "Dolphin". Standalone Dolphin has no overlay support, so bezels need the core.
    _s("gc", "Nintendo GameCube", "GC", (".iso", ".gcm", ".gcz", ".rvz", ".ciso", ".wia", ".tgc", ".dol", ".elf", ".m3u"),
       ("dolphin-emu", "Dolphin", "Ishiiruka"), extra={"note": DOLPHIN_NOTE}),
    # Bezel art is 4:3, but the Dolphin core's "Widescreen (Wii)" option defaults to enabled: switch it off
    # per game (setting "dolphin_4_3") so Wii games render 4:3 inside the bezel instead of being squeezed.
    _s("wii", "Nintendo Wii", "Wii", (".iso", ".wbfs", ".rvz", ".gcz", ".ciso", ".wia", ".wad", ".dol", ".elf", ".m3u"),
       ("dolphin-emu", "Dolphin", "Ishiiruka"),
       extra={"note": DOLPHIN_NOTE, "core_options": {"dolphin_widescreen": "disabled"},
              "core_options_setting": "dolphin_4_3", "core_option_prefix": "dolphin_"}),
    _s("megadrive", "Sega Mega Drive / Genesis", "MegaDrive", (".md", ".gen", ".smd", ".bin", ".68k", ".sgd", ".zip", ".7z"),
       ("Genesis Plus GX", "Genesis Plus GX Wide", "PicoDrive", "BlastEm"), folders=("genesis", "megadrivejp", "genesiswide")),
    _s("mastersystem", "Sega Master System", "MasterSystem", (".sms", ".zip", ".7z"), ("Genesis Plus GX", "PicoDrive", "Gearsystem", "SMS Plus GX")),
    _s("gamegear", "Sega Game Gear", "GameGear", (".gg", ".zip", ".7z"), ("Genesis Plus GX", "PicoDrive", "Gearsystem", "SMS Plus GX")),
    _s("sg-1000", "Sega SG-1000", "SG-1000", (".sg", ".zip", ".7z"), ("Genesis Plus GX", "Gearsystem", "blueMSX")),
    _s("segacd", "Sega CD / Mega-CD", "SegaCD", (".chd", ".cue", ".iso", ".m3u"), ("Genesis Plus GX", "PicoDrive"),
       folders=("megacd", "megacdjp"), secondary=(".bin",)),
    _s("sega32x", "Sega 32X", "Sega32X", (".32x", ".zip", ".7z"), ("PicoDrive",), folders=("sega32xjp", "sega32xna")),
    _s("saturn", "Sega Saturn", "Saturn", (".chd", ".cue", ".m3u", ".ccd", ".iso"), ("Beetle Saturn", "Kronos", "YabaSanshiro", "Yabause"),
       folders=("saturnjp",), secondary=(".bin",)),
    _s("dreamcast", "Sega Dreamcast", "Dreamcast", (".chd", ".cdi", ".gdi", ".cue", ".m3u"), ("Flycast",), secondary=(".bin", ".raw")),
    _s("naomi", "Sega Naomi", "Naomi", (".zip", ".7z", ".chd", ".lst", ".dat"), ("Flycast",)),
    _s("atomiswave", "Sammy Atomiswave", "Atomiswave", (".zip", ".7z"), ("Flycast",)),
    _s("pcengine", "PC Engine", "PCEngine", (".pce", ".zip", ".7z"), ("Beetle PCE Fast", "Beetle PCE")),
    _s("tg16", "TurboGrafx-16", "TG16", (".pce", ".zip", ".7z"), ("Beetle PCE Fast", "Beetle PCE")),
    _s("pcenginecd", "PC Engine CD", "PCE-CD", (".chd", ".cue", ".m3u", ".ccd"), ("Beetle PCE Fast", "Beetle PCE"), secondary=(".bin",)),
    _s("tg-cd", "TurboGrafx-CD", "TG-CD", (".chd", ".cue", ".m3u", ".ccd"), ("Beetle PCE Fast", "Beetle PCE"), secondary=(".bin",)),
    _s("supergrafx", "PC Engine SuperGrafx", "SuperGrafx", (".pce", ".sgx", ".zip", ".7z"), ("Beetle SuperGrafx", "Beetle PCE")),
    _s("ngp", "Neo Geo Pocket", "NGP", (".ngp", ".zip", ".7z"), ("Beetle NeoPop", "RACE")),
    _s("ngpc", "Neo Geo Pocket Color", "NGPC", (".ngc", ".ngpc", ".zip", ".7z"), ("Beetle NeoPop", "RACE")),
    _s("wonderswan", "WonderSwan", "WonderSwan", (".ws", ".zip", ".7z"), ("Beetle WonderSwan", "Beetle Cygne")),
    _s("wonderswancolor", "WonderSwan Color", "WonderSwanColor", (".wsc", ".zip", ".7z"), ("Beetle WonderSwan", "Beetle Cygne")),
    _s("atari2600", "Atari 2600", "Atari2600", (".a26", ".bin", ".zip", ".7z"), ("Stella", "Stella 2014")),
    _s("atari5200", "Atari 5200", "Atari5200", (".a52", ".bin", ".zip", ".7z"), ("a5200", "Atari800")),
    _s("atari7800", "Atari 7800", "Atari7800", (".a78", ".bin", ".zip", ".7z"), ("ProSystem",)),
    _s("atari800", "Atari 800", "Atari800", (".atr", ".xex", ".xfd", ".car", ".zip", ".7z"), ("Atari800",)),
    _s("atarilynx", "Atari Lynx", "AtariLynx", (".lnx", ".zip", ".7z"), ("Handy", "Beetle Lynx")),
    _s("atarijaguar", "Atari Jaguar", "AtariJaguar", (".j64", ".jag", ".zip", ".7z"), ("Virtual Jaguar",)),
    _s("atarist", "Atari ST", "AtariST", (".st", ".stx", ".msa", ".zip", ".7z"), ("Hatari",)),
    _s("colecovision", "ColecoVision", "ColecoVision", (".col", ".rom", ".zip", ".7z"), ("blueMSX", "Gearcoleco")),
    _s("intellivision", "Intellivision", "Intellivision", (".int", ".bin", ".rom", ".zip", ".7z"), ("FreeIntv",)),
    _s("vectrex", "GCE Vectrex", "GCEVectrex", (".vec", ".gam", ".bin", ".zip", ".7z"), ("vecx",)),
    _s("videopac", "Magnavox Odyssey 2 / Videopac", "Videopac", (".bin", ".zip", ".7z"), ("O2EM",), folders=("odyssey2",)),
    _s("msx", "MSX", "MSX", (".rom", ".mx1", ".mx2", ".dsk", ".cas", ".zip", ".7z"), ("blueMSX", "fMSX"), folders=("msx1",)),
    _s("msx2", "MSX2", "MSX2", (".rom", ".mx2", ".dsk", ".zip", ".7z"), ("blueMSX", "fMSX")),
    _s("c64", "Commodore 64", "C64", (".d64", ".t64", ".tap", ".prg", ".crt", ".g64", ".zip", ".7z"), ("VICE x64", "VICE x64sc")),
    _s("amiga", "Commodore Amiga", "Amiga", (".adf", ".hdf", ".lha", ".ipf", ".zip", ".7z"), ("PUAE",), folders=("amiga600", "amiga1200")),
    _s("amigacd32", "Amiga CD32", "CD32", (".chd", ".cue", ".iso"), ("PUAE",), secondary=(".bin",)),
    _s("cdtv", "Commodore CDTV", "CDTV", (".chd", ".cue", ".iso"), ("PUAE",), secondary=(".bin",)),
    _s("amstradcpc", "Amstrad CPC", "AmstradCPC", (".dsk", ".sna", ".cdt", ".zip", ".7z"), ("Caprice32", "CrocoDS")),
    _s("apple2", "Apple II", "AppleII", (".dsk", ".do", ".po", ".nib", ".woz", ".zip"), ("minivmac",)),
    _s("x68000", "Sharp X68000", "X68000", (".dim", ".hdf", ".xdf", ".m3u", ".zip", ".7z"), ("PX68k",)),
    _s("zxspectrum", "ZX Spectrum", "ZXSpectrum", (".tzx", ".tap", ".z80", ".sna", ".dsk", ".zip", ".7z"), ("Fuse",)),
    _s("zx81", "Sinclair ZX81", "ZX81", (".p", ".tzx", ".t81", ".zip"), ("81",)),
    _s("arcade", "Arcade (MAME / FBNeo)", "MAME", (".zip", ".7z", ".chd"),
       ("MAME 2003-Plus", "FinalBurn Neo", "MAME", "MAME 2010", "MAME 2003 (0.78)", "MAME 2000", "FB Alpha 2012"),
       folders=("mame", "fbneo", "fba", "cps", "cps1", "cps2", "cps3", "neogeo", "mame-advmame", "mame-mame4all")),
    _s("arcadia", "Emerson Arcadia 2001", "Arcadia2001", (".bin", ".zip", ".7z"), ("MAME",)),
    _s("scv", "Epoch Super Cassette Vision", "SCV", (".bin", ".0", ".zip", ".7z"), ("MAME",)),
    _s("trs-80", "Tandy TRS-80", "TRS-80", (".dsk", ".cas", ".zip"), ("MAME",)),
    _s("fmtowns", "FM Towns Marty", "FMTownsMarty", (".chd", ".cue", ".iso", ".zip"), ("MAME",)),
)

_BY_FOLDER: dict[str, System] = {}
for _sys in SYSTEMS:
    for _f in _sys.all_folders:
        _BY_FOLDER.setdefault(_f.lower(), _sys)

BY_KEY: dict[str, System] = {s.key: s for s in SYSTEMS}


def system_for_folder(folder_name: str) -> System | None:
    return _BY_FOLDER.get(folder_name.lower())


def all_bezel_systems() -> list[str]:
    return sorted({s.bezel_system for s in SYSTEMS})
