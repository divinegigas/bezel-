import os
import time

from bezel_builder import paths


def ra_cfg(d, extra=""):
    d.mkdir(parents=True, exist_ok=True)
    (d / "retroarch.cfg").write_text(f'video_driver = "vulkan"\n{extra}')
    return d


def ds_cfg(d):
    d.mkdir(parents=True, exist_ok=True)
    (d / "settings.ini").write_text("[Main]\nSettingsVersion = 3\n\n[Console]\nRegion = Auto\n")
    return d


def test_standard_flatpak_retroarch(home):
    root = ra_cfg(home / ".var/app/org.libretro.RetroArch/config/retroarch")
    ra = paths.detect_retroarch()
    assert ra.root == root and ra.flatpak


def test_retroarch_found_by_search_in_unusual_place(home):
    root = ra_cfg(home / ".local/share/Steam/steamapps/common/RetroArch/config")
    assert paths.detect_retroarch().root == root


def test_newest_config_wins(home):
    old = ra_cfg(home / ".config/retroarch-old")
    new = ra_cfg(home / ".local/share/retroarch-new")
    t = time.time()
    os.utime(old / "retroarch.cfg", (t - 1000, t - 1000))
    found = [r.root for r in paths.find_retroarch_all()]
    assert found.index(new) < found.index(old)


def test_installed_but_never_configured_retroarch(home):
    (home / ".var/app/org.libretro.RetroArch").mkdir(parents=True)
    ra = paths.detect_retroarch()
    assert ra and ra.root == home / ".var/app/org.libretro.RetroArch/config/retroarch"


def test_duckstation_via_emudeck_save_links(home):
    real = ds_cfg(home / "somewhere/odd/duckstation-data")
    (real / "memcards").mkdir()
    roms = home / "Emulation/roms"
    roms.mkdir(parents=True)
    (home / "Emulation/saves/duckstation").mkdir(parents=True)
    os.symlink(real / "memcards", home / "Emulation/saves/duckstation/saves")
    ds = paths.detect_duckstation(roms)
    assert ds and os.path.realpath(ds.root) == os.path.realpath(real)


def test_duckstation_standard_and_not_other_emulators(home):
    other = home / ".config/someemu"
    other.mkdir(parents=True)
    (other / "settings.ini").write_text("[General]\nfoo = 1\n")       # not DuckStation
    assert paths.detect_duckstation() is None
    root = ds_cfg(home / ".local/share/duckstation")
    ds = paths.detect_duckstation()
    assert ds.root == root and ds.kind == "appimage"


def test_sandbox_ignores_redirected_xdg(home, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(home / ".var/app/it.mijorus.gearlever/data"))
    monkeypatch.setattr(paths, "in_flatpak_sandbox", lambda: True)
    assert paths.data_dir() == home / ".local/share/bezel-builder"


def make_retrodeck(home, tmp_path):
    """RetroDECK: ROMs on an external drive, configs inside its Flatpak, cores inside its /app."""
    drive = tmp_path / "run/media/me/Data Vault/Retro Games/retrodeck"
    roms = drive / "roms"
    (roms / "snes").mkdir(parents=True)
    (roms / "snes" / "Super Mario World (USA).sfc").write_bytes(b"\0")
    for d in ("bios", "ES-DE"):
        (drive / d).mkdir()
    cfg = home / ".var/app/net.retrodeck.retrodeck/config"
    (cfg / "retrodeck").mkdir(parents=True)
    import json
    (cfg / "retrodeck/retrodeck.json").write_text(json.dumps(
        {"paths": {"rd_home_path": str(drive), "roms_path": str(roms)}}))
    ra_cfg(cfg / "retroarch", 'libretro_directory = "/app/retrodeck/components/retroarch/rd_extras/cores"\n'
                              'libretro_info_path = "/app/retrodeck/components/retroarch/rd_extras/cores"\n')
    ds_cfg(cfg / "duckstation")
    cores = (home / ".local/share/flatpak/app/net.retrodeck.retrodeck/current/active/files"
             "/retrodeck/components/retroarch/rd_extras/cores")
    cores.mkdir(parents=True)
    (cores / "snes9x_libretro.so").write_bytes(b"")
    (cores / "snes9x_libretro.info").write_text('corename = "Snes9x"\n')
    return roms, cfg


def test_retrodeck_found_from_rom_folder(home, tmp_path):
    roms, cfg = make_retrodeck(home, tmp_path)
    ra_cfg(home / ".var/app/org.libretro.RetroArch/config/retroarch")      # a separate RetroArch also exists
    ra = paths.detect_retroarch(roms)
    assert ra.root == cfg / "retroarch"                                     # the one the ROM folder belongs to
    from bezel_builder.writers.retroarch import installed_cores
    assert installed_cores(ra) == {"Snes9x"}                                # /app/... translated to the host
    ds = paths.detect_duckstation(roms)
    assert ds.root == cfg / "duckstation" and ds.kind == "retrodeck" and ds.can_read_home


def test_retrodeck_legacy_cfg_and_folder_clues(home, tmp_path):
    roms, cfg = make_retrodeck(home, tmp_path)
    (cfg / "retrodeck/retrodeck.json").unlink()
    assert paths.rom_root_is_retrodeck(roms)                                # folder looks like RetroDECK
    (cfg / "retrodeck/retrodeck.cfg").write_text(f'[paths]\nrdhome={roms.parent}\nroms_folder={roms}\n')
    assert paths.retrodeck_paths()["roms_path"] == str(roms)


def test_retrodeck_end_to_end_apply(home, tmp_path):
    from bezel_builder.config import Settings
    from bezel_builder.engine import Engine
    from bezel_builder.sources.bezelproject import LocalSource
    from tests.conftest import FIX
    roms, cfg = make_retrodeck(home, tmp_path)
    eng = Engine(Settings(rom_root=str(roms)), data_root=home / ".local/share/bezel-builder", offline=True,
                 sources={"theme": LocalSource(FIX / "bezels", id="theme")})
    assert eng.retroarch.root == cfg / "retroarch"
    eng.scan()
    eng.match_all()
    counts = eng.apply(eng.plan())
    assert counts["errors"] == 0
    o = (cfg / "retroarch/config/Snes9x/Super Mario World (USA).cfg").read_text()
    assert 'input_overlay_enable = "true"' in o and str(cfg / "retroarch/overlays/bezel-builder") in o
    eng.undo_all()
    assert not (cfg / "retroarch/config/Snes9x").exists()


def test_retrodeck_rom_folder_autodetected(home, tmp_path):
    roms, _ = make_retrodeck(home, tmp_path)
    assert paths.detect_rom_roots()[0] == roms
