import zipfile
from pathlib import Path

import pytest

from ra2_launcher import core, engine, gamefiles, mods, paths, steam, veraconfig
from ra2_launcher.settings import Settings


def test_vdf_parser_handles_nesting_comments_and_escapes():
    d = steam.parse_vdf('"A" { "Key" "v\\"q" // c\n "sub" { "x" "1" } }')
    assert d == {"a": {"key": 'v"q', "sub": {"x": "1"}}}


def test_finds_steam_install_in_second_library(home, steam_game):
    found = steam.find_installs()
    assert [i.folder for i in found] == [steam_game]
    assert found[0].installdir == "Command & Conquer Red Alert II"


def test_flatpak_root_is_found(tmp_path, monkeypatch):
    h = tmp_path / "h"
    root = h / ".var/app/com.valvesoftware.Steam/.local/share/Steam"
    (root / "steamapps/common/RA2").mkdir(parents=True)
    (root / "steamapps/appmanifest_2229850.acf").write_text('"AppState" { "installdir" "RA2" }')
    assert [i.folder for i in steam.find_installs(h)] == [root / "steamapps/common/RA2"]


def test_check_is_case_insensitive(steam_game):
    c = gamefiles.check(steam_game)
    assert c.ok and c.missing == []
    assert c.files == 6               # steam_api.dll skipped


def test_xdg_data_home_respected(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert paths.vera_dir() == tmp_path / "xdg/VERA20k"
    monkeypatch.setenv("XDG_DATA_HOME", "relative/ignored")
    assert paths.vera_dir() == Path.home() / ".local/share/VERA20k"


def test_import_copies_verifies_and_writes_config(home, steam_game):
    s = Settings.load()
    seen = []
    c = core.import_game(s, steam_game, lambda d, t, m: seen.append((d, t)))
    assert c.ok and (s.store / "Movies/intro.bik").is_file()
    assert not (s.store / "steam_api.dll").exists()
    assert (s.store / "RA2.MIX").read_bytes() == (steam_game / "RA2.MIX").read_bytes()
    assert seen[-1][0] == seen[-1][1]
    assert veraconfig.current_ra2_dir() == s.store.as_posix()
    assert 'settings_dir = "."' in paths.vera_config().read_text()
    assert Settings.load().source == str(steam_game)
    st = core.status(Settings.load())
    assert st.game_ok and st.config_ok
    # source untouched
    assert (steam_game / "steam_api.dll").exists()


def test_reimport_replaces_store_atomically(home, steam_game):
    s = Settings.load()
    core.import_game(s, steam_game)
    (s.store / "stale.txt").write_text("x")
    core.import_game(s, steam_game)
    assert not (s.store / "stale.txt").exists()
    assert not s.store.with_name("game.partial").exists() and not s.store.with_name("game.old").exists()


def test_import_rejects_folder_without_mix(home, tmp_path):
    (tmp_path / "empty").mkdir()
    with pytest.raises(gamefiles.CopyError):
        core.import_game(Settings.load(), tmp_path / "empty")


CONFIG = """# my notes
[paths]
# Point this to your game
ra2_dir = "/old/place"   # trailing
mod = "YuriHD2D"

[ini]
profile = "yr"

[graphics]
translucent_fog = true
"""


def test_config_edit_keeps_everything_else(tmp_path):
    cfg = tmp_path / "config.toml"
    cfg.write_text(CONFIG)
    backup = veraconfig.write_ra2_dir(Path("/new/place"), cfg)
    out = cfg.read_text()
    assert out == CONFIG.replace('ra2_dir = "/old/place"   # trailing', 'ra2_dir = "/new/place"')
    assert backup and backup.read_text() == CONFIG
    assert veraconfig.get_paths_key(out, "mod") == "YuriHD2D"


def test_config_fills_commented_example_or_adds_section():
    t = "[paths]\n# ra2_dir = \"C:/x\"\n[gameplay]\ninput_delay_ticks = 15\n"
    assert veraconfig.set_paths_key(t, "ra2_dir", "/g") == \
        "[paths]\n# ra2_dir = \"C:/x\"\nra2_dir = \"/g\"\n[gameplay]\ninput_delay_ticks = 15\n"
    assert veraconfig.set_paths_key("[ini]\nprofile = \"yr\"\n", "ra2_dir", '/a "b"').startswith(
        '[paths]\nra2_dir = "/a \\"b\\""\n')
    assert veraconfig.get_paths_key('[paths]\nra2_dir = "/a \\"b\\""\n', "ra2_dir") == '/a "b"'


def _zip(path: Path, files: dict[str, bytes]) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        for n, b in files.items():
            z.writestr(n, b)
    return path


def test_mod_import_strips_wrapper_folders(home, tmp_path):
    z = _zip(tmp_path / "Yuri_HD-2D_1.1_VERA_pack.zip", {
        "Yuri HD-2D 1.1/readme.txt": b"hi",
        "Yuri HD-2D 1.1/YuriHD2D/expandmd90.mix": b"m" * 10,
        "Yuri HD-2D 1.1/YuriHD2D/artmd.ini": b"[x]",
    })
    assert mods.suggest_name(z) == "YuriHD2D"
    r = mods.import_mod(z)
    assert r.name == "YuriHD2D" and r.files == 2 and r.subfolders == []
    assert sorted(p.name for p in (paths.mods_dir() / "YuriHD2D").iterdir()) == ["artmd.ini", "expandmd90.mix"]
    assert mods.list_mods() == ["YuriHD2D"]
    assert [p.name for p in paths.mods_dir().iterdir()] == ["YuriHD2D"]       # no temp leftovers


def test_mod_import_prefers_mod_ini_and_warns_on_subfolders(home, tmp_path):
    src = tmp_path / "MyMod-folder/inner"
    (src / "extras").mkdir(parents=True)
    (src / "mod.ini").write_text("[Mod]")
    (src / "rulesmd.ini").write_text("[x]")
    (src / "extras/thing.shp").write_bytes(b"s")
    r = mods.import_mod(tmp_path / "MyMod-folder", "My Mod")
    assert r.subfolders == ["extras"] and (paths.mods_dir() / "My Mod/mod.ini").is_file()
    with pytest.raises(mods.ModError):
        mods.import_mod(tmp_path / "MyMod-folder", "My Mod")
    mods.import_mod(tmp_path / "MyMod-folder", "My Mod", replace=True)


def test_mod_import_rejects_zip_slip_and_empty(home, tmp_path):
    with pytest.raises(mods.ModError):
        mods.import_mod(_zip(tmp_path / "bad.zip", {"../../evil.mix": b"x"}), "Bad")
    with pytest.raises(mods.ModError):
        mods.import_mod(_zip(tmp_path / "docs.zip", {"a/readme.txt": b"x"}), "Docs")
    assert not (home / "evil.mix").exists()


def test_launch_bundled_engine_env(home, fake_engine, tmp_path, monkeypatch):
    appdir = tmp_path / "appdir"
    root = appdir / engine.BUNDLED_REL
    (root / "usr/bin").mkdir(parents=True)
    exe = root / "usr/bin/vera20k"
    exe.write_bytes(fake_engine.read_bytes())
    exe.chmod(0o755)
    (root / "VERSION").write_text("0.4.3")
    monkeypatch.setenv("APPDIR", str(appdir))
    monkeypatch.setenv("APPIMAGE", "/home/me/RA2_Launcher.AppImage")
    e = engine.find()
    assert e.kind == "bundled" and e.version == "0.4.3"
    assert e.command("YuriHD2D")[1:] == ["--mod", "YuriHD2D"] and e.command(None)[1:] == ["--no-mod"]
    assert engine.start(e, "YuriHD2D").wait() == 0
    log = engine.launch_log().read_text()
    assert "args: --mod YuriHD2D" in log
    assert f"cwd: {paths.vera_dir()}" in log
    assert "appimage: unset" in log and f"appdir: {appdir}" in log


def test_launch_failure_exit_code_and_tail(home, fake_engine, monkeypatch):
    monkeypatch.setenv("FAKE_EXIT", "3")
    e = engine.find(str(fake_engine))
    assert e.version == "0.4.3"
    assert engine.start(e, None).wait() == 3
    assert "args: --no-mod" in engine.tail(engine.launch_log())


def test_vulkan_status_never_raises():
    v = engine.vulkan_status(run_vulkaninfo=False)
    assert isinstance(v.ok, bool) and v.detail
