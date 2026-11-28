from pathlib import Path

import pytest

from bezel_builder.identify import chd, dscache, ps1
from bezel_builder.identify.gamedb import GameDB
from tests.conftest import DISCSETS_YAML, FIX, GAMEDB_YAML

PSX = FIX / "roms" / "psx"


def test_normalize_exe():
    assert ps1.normalize_exe("cdrom:\\SLUS_007.00;1") == "SLUS-00700"
    assert ps1.normalize_exe("cdrom:SCES_012.34;1") == "SCES-01234"
    assert ps1.normalize_exe("cdrom:\\DIR\\SLPS_123.45") == "SLPS-12345"
    assert ps1.normalize_disc_id("SLUS00700") == "SLUS-00700"


@pytest.mark.parametrize("name,serial", [
    ("Final Fantasy VII (USA) (Disc 1).cue", "SCUS-94163"),   # cue -> MODE2/2352 bin
    ("Final Fantasy VII (USA) (Disc 2).bin", "SCUS-94164"),   # raw bin, sync-detected
    ("Crash Bandicoot (USA).iso", "SCUS-94900"),              # 2048-byte iso
    ("Spyro the Dragon.pbp", "SCUS-94228"),                   # PSP eboot PARAM.SFO
    ("Metal Gear Solid (USA).m3u", "SLUS-00594"),             # m3u -> first disc
])
def test_serial_from_disc_header(name, serial):
    assert ps1.serial_from_file(PSX / name) == serial


@pytest.mark.skipif(not chd.available(), reason="libchdr not installed")
def test_serial_from_chd():
    assert ps1.serial_from_file(PSX / "Tony Hawk's Pro Skater 2 (USA).chd") == "SLUS-01108"


def test_non_disc_returns_none():
    assert ps1.serial_from_file(PSX / "readme.txt") is None


def test_identify_order(tmp_path):
    db = GameDB.parse(GAMEDB_YAML, DISCSETS_YAML)
    f = PSX / "Crash Bandicoot (USA).iso"
    assert ps1.identify(f, {str(f): "SCUS-00001"}, db) == ("SCUS-00001", "duckstation-cache")
    assert ps1.identify(f, {}, db) == ("SCUS-94900", "disc-header")
    fake = tmp_path / "Final Fantasy VII (USA) (Disc 2).chd"
    fake.write_bytes(b"not a chd")
    assert ps1.identify(fake, {}, db) == ("SCUS-94164", "filename")
    assert ps1.identify(tmp_path / "nothing.chd", {}, db) == (None, "")


def test_gamedb_parse():
    db = GameDB.parse(GAMEDB_YAML, DISCSETS_YAML)
    assert db.save_name("SCUS-94163") == "Final Fantasy VII (USA) (Disc 1)"
    assert db.canonical("SCUS-94290") == "SCUS-94228"          # codes alias
    assert db.disc_set_first("SCUS-94164") == "SCUS-94163"
    assert db.disc_set_first("SCUS-94900") == "SCUS-94900"
    assert db.serial_for_title("metal gear solid (usa) (disc 2)") == "SLUS-00776"
    assert GameDB.from_json(db.to_json()).save_name("SLUS-00067").startswith("Castlevania")


def test_duckstation_cache_roundtrip(tmp_path):
    p = tmp_path / "gamelist.cache"
    dscache.write(p, {"/roms/a.chd": "SLUS-00001", "/roms/b.m3u": "SCES-00002"})
    assert dscache.read(p) == {"/roms/a.chd": "SLUS-00001", "/roms/b.m3u": "SCES-00002"}
    dscache.write(p, {"/x": "Y"}, version=40)
    assert dscache.read(p) == {}                                 # unknown version: ignored, never guessed
    assert dscache.read(tmp_path / "missing") == {}
