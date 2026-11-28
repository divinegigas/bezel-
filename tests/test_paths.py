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
