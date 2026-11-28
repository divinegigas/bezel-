from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

FIX = Path(__file__).resolve().parent / "fixtures"
SCRATCH_LIBCHDR = os.environ.get("BEZEL_BUILDER_LIBCHDR")

GAMEDB_YAML = '''\
SCUS-94163:
  name: "Final Fantasy VII (Disc 1)"
  saveName: "Final Fantasy VII (USA) (Disc 1)"
  controllers:
    - DigitalController
SCUS-94164:
  name: "Final Fantasy VII (Disc 2)"
  saveName: "Final Fantasy VII (USA) (Disc 2)"
SCUS-94900:
  name: "Crash Bandicoot"
  saveName: "Crash Bandicoot (USA)"
SCUS-94228:
  name: "Spyro the Dragon"
  saveName: "Spyro the Dragon (USA)"
  codes:
    - SCUS-94228
    - SCUS-94290
SLUS-00594:
  name: "Metal Gear Solid (Disc 1)"
  saveName: "Metal Gear Solid (USA) (Disc 1)"
SLUS-00776:
  name: "Metal Gear Solid (Disc 2)"
  saveName: "Metal Gear Solid (USA) (Disc 2)"
SLUS-00067:
  name: "Castlevania: Symphony of the Night"
  saveName: "Castlevania - Symphony of the Night (USA)"
SLUS-01108:
  name: "Tony Hawk's Pro Skater 2"
  saveName: "Tony Hawk's Pro Skater 2 (USA)"
'''
DISCSETS_YAML = '''\
- name: "Final Fantasy VII"
  saveName: "Final Fantasy VII (USA)"
  serials:
    - SCUS-94163
    - SCUS-94164
- name: "Metal Gear Solid"
  serials:
    - SLUS-00594
    - SLUS-00776
'''


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    return h


@pytest.fixture
def gamedb():
    from bezel_builder.identify.gamedb import GameDB
    return GameDB.parse(GAMEDB_YAML, DISCSETS_YAML)


@pytest.fixture
def roms(home):
    """A copy of the fake ROM tree inside HOME (as EmuDeck lays it out)."""
    dest = home / "Emulation" / "roms"
    shutil.copytree(FIX / "roms", dest)
    return dest


@pytest.fixture
def retroarch(home):
    from bezel_builder.paths import RetroArchPaths
    root = home / ".var/app/org.libretro.RetroArch/config/retroarch"
    (root / "cores").mkdir(parents=True)
    (root / "info").mkdir()
    (root / "overlays").mkdir()
    (root / "retroarch.cfg").write_text('auto_overrides_enable = "true"\ninput_overlay_opacity = "0.700000"\n')
    for so, name in (("mednafen_psx_hw", "Beetle PSX HW"), ("swanstation", "SwanStation"), ("snes9x", "Snes9x")):
        (root / "cores" / f"{so}_libretro.so").write_bytes(b"")
        (root / "info" / f"{so}_libretro.info").write_text(f'corename = "{name}"\n')
    # EmuDeck-style content-directory override that sets overlay scale (must be overridden by us)
    (root / "config" / "Beetle PSX HW").mkdir(parents=True)
    (root / "config" / "Beetle PSX HW" / "psx.cfg").write_text(
        'input_overlay_scale_landscape = "1.060000"\ninput_overlay_aspect_adjust_landscape = "0.100000"\n')
    return RetroArchPaths(root, True)


@pytest.fixture
def duckstation(home):
    from bezel_builder.paths import DuckStationPaths
    root = home / ".local/share/duckstation"
    (root / "gamesettings").mkdir(parents=True)
    (root / "settings.ini").write_text("[Main]\nApplyGameSettings = true\n")
    return DuckStationPaths(root, "appimage")


@pytest.fixture
def engine(home, roms, retroarch, duckstation, gamedb):
    from bezel_builder.config import Settings
    from bezel_builder.engine import Engine
    from bezel_builder.sources.bezelproject import LocalSource
    s = Settings()
    eng = Engine(s, data_root=home / ".local/share/bezel-builder", offline=True,
                 sources={"theme": LocalSource(FIX / "bezels", id="theme")}, gamedb=gamedb,
                 rom_root=roms, retroarch=retroarch, duckstation=duckstation)
    return eng


def snapshot(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}
