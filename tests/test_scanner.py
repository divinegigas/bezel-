from bezel_builder import scanner
from bezel_builder.systems import system_for_folder


def by_title(scans):
    return {g.path.name: g for s in scans for g in s.games}


def test_detects_known_systems_only(roms):
    keys = [s.key for s, _ in scanner.detect_systems(roms)]
    assert keys == ["psx", "snes", "gba"]
    assert system_for_folder("genesis").key == "megadrive"
    assert system_for_folder("unknownsystem") is None


def test_psx_games(roms):
    games = by_title(scanner.scan(roms))
    names = set(games)
    # m3u consumes its discs (in .hidden/); cue consumes its bin; loose discs grouped
    assert "Metal Gear Solid (USA).m3u" in names
    assert not any("Metal Gear Solid (USA) (Disc" in n for n in names)
    assert "Final Fantasy VII (USA) (Disc 1).cue" in names
    assert "Final Fantasy VII (USA) (Disc 2).cue" not in names
    assert not any(n.endswith(".bin") for n in names)
    assert {"Crash Bandicoot (USA).iso", "Spyro the Dragon.pbp", "Tony Hawk's Pro Skater 2 (USA).chd",
            "Castlevania SOTN.cue", "My Homebrew Demo.cue"} <= names
    assert "readme.txt" not in names and "cover.png" not in names


def test_multidisc(roms):
    games = by_title(scanner.scan(roms))
    ff7 = games["Final Fantasy VII (USA) (Disc 1).cue"]
    assert ff7.is_multidisc and [d.name for d in ff7.discs] == [
        "Final Fantasy VII (USA) (Disc 1).cue", "Final Fantasy VII (USA) (Disc 2).cue"]
    assert ff7.display_title == "Final Fantasy VII (USA)"
    assert ff7.launch_stems == ["Final Fantasy VII (USA) (Disc 1)", "Final Fantasy VII (USA) (Disc 2)"]
    mgs = games["Metal Gear Solid (USA).m3u"]
    assert mgs.launch_stems[0] == "Metal Gear Solid (USA)" and len(mgs.discs) == 2


def test_snes_and_ignored(roms):
    games = by_title(scanner.scan(roms))
    assert "Chrono Trigger (USA).zip" in games and "systeminfo.txt" not in games
    assert games["Super Mario World (USA).sfc"].key == "snes/Super Mario World (USA).sfc"


def test_disabled_systems(roms):
    assert [s.system.key for s in scanner.scan(roms, {"psx"})] == ["snes", "gba"]


def test_scan_never_modifies_roms(roms):
    from tests.conftest import snapshot
    before = snapshot(roms)
    scanner.scan(roms)
    assert snapshot(roms) == before


def test_system_extension_beats_ignore_list(tmp_path):
    d = tmp_path / "megadrive"
    d.mkdir()
    (d / "Sonic The Hedgehog (USA, Europe).md").write_bytes(b"\0")
    (d / "readme.md").write_text("notes")
    names = [g.path.name for s in scanner.scan(tmp_path) for g in s.games]
    assert names == ["Sonic The Hedgehog (USA, Europe).md"]
