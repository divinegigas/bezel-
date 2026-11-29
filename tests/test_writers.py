"""End-to-end over the fake ROM tree: plan, dry run, apply, re-apply, undo."""
from pathlib import Path

import pytest

from bezel_builder import cfgfile, paths
from tests.conftest import snapshot


def run(engine):
    engine.scan()
    engine.identify()
    engine.match_all()
    return engine.plan()


def ra_override(retroarch, core, stem) -> dict:
    p = retroarch.overrides_dir / core / f"{stem}.cfg"
    return cfgfile.ra_parse(p.read_text())


def test_matches_on_fixture_tree(engine):
    engine.scan()
    engine.identify()
    ms = engine.match_all()
    st = {k.split("/", 1)[1]: (m.status, m.entry.name if m.entry else None) for k, m in ms.items()}
    assert st["Final Fantasy VII (USA) (Disc 1).cue"] == ("exact", "Final Fantasy VII (USA) (Disc 1)")
    assert st["Castlevania SOTN.cue"] == ("serial", "Castlevania - Symphony of the Night (USA)")
    assert st["Spyro the Dragon.pbp"][0] in ("serial", "normalized")
    assert st["Metal Gear Solid (USA).m3u"] == ("serial", "Metal Gear Solid (USA) (Disc 1)")
    assert st["My Homebrew Demo.cue"] == ("fallback", "Sony-PlayStation")
    assert st["Super Metroid (USA).smc"][0] == "normalized"
    assert st["Legend of Zelda, The - A Link to the Past (USA).sfc"][0] == "exact"
    assert st["Zzyzx Homebrew (World).sfc"][0] == "none"   # no SNES system bezel in the fixture set
    assert st["Some GBA Game (USA).gba"][0] == "none"       # no GBA set at all


def test_dry_run_writes_nothing(engine, home):
    before = snapshot(home)
    plan = run(engine)
    assert plan.ops
    statuses = {engine.op_status(op) for op in plan.ops}
    assert statuses <= {"create", "update", "unchanged", "backup+merge", "backup+overwrite"}
    after = snapshot(home)
    # only caches (hole detection) may appear, inside the app's own data dir
    new = set(after) - set(before)
    assert all(p.startswith(".local/share/bezel-builder/cache/") or p == ".local/share/bezel-builder/last-apply.log"
               for p in new)


def test_apply_retroarch(engine, retroarch):
    plan = run(engine)
    counts = engine.apply(plan)
    assert counts["errors"] == 0 and counts["written"] > 0
    for core in ("Beetle PSX HW", "SwanStation"):
        o = ra_override(retroarch, core, "Final Fantasy VII (USA) (Disc 1)")
        assert o["input_overlay_enable"] == "true" and o["input_overlay_opacity"] == "1.000000"
        # explicitly neutralises EmuDeck's content-dir overlay scale / aspect values
        assert o["input_overlay_aspect_adjust_landscape"] == "0.000000"
        assert float(o["input_overlay_scale_landscape"]) == pytest.approx(108 / 104, abs=1e-5)
        assert o["aspect_ratio_index"] == "20"
        ocfg = Path(o["input_overlay"])
        assert ocfg.is_file() and ocfg.is_relative_to(retroarch.overlays_dir / "bezel-builder")
        assert 'overlay0_overlay = "Final Fantasy VII (USA) (Disc 1).png"' in ocfg.read_text()
        assert (ocfg.parent / "Final Fantasy VII (USA) (Disc 1).png").is_file()
    # disc 2 file gets the disc-2 bezel
    o2 = ra_override(retroarch, "Beetle PSX HW", "Final Fantasy VII (USA) (Disc 2)")
    assert o2["input_overlay"].endswith("Final Fantasy VII (USA) (Disc 2).cfg")
    # m3u launch name and its disc files
    assert ra_override(retroarch, "SwanStation", "Metal Gear Solid (USA)")["input_overlay"].endswith("(Disc 1).cfg")
    assert ra_override(retroarch, "SwanStation", "Metal Gear Solid (USA) (Disc 2)")["input_overlay"].endswith("(Disc 2).cfg")
    # SNES only for the installed SNES core; never for cores that aren't installed
    assert ra_override(retroarch, "Snes9x", "Super Mario World (USA)")["input_overlay_enable"] == "true"
    assert not (retroarch.overrides_dir / "bsnes").exists()
    assert not (retroarch.overrides_dir / "Beetle PSX").exists()
    # EmuDeck's own file is untouched
    assert "1.060000" in (retroarch.overrides_dir / "Beetle PSX HW" / "psx.cfg").read_text()


def test_apply_duckstation(engine, duckstation):
    engine.apply(run(engine))
    gs = duckstation.gamesettings_dir
    ff7 = cfgfile.ini_get_section((gs / "SCUS-94163.ini").read_text(), "BorderOverlay")
    assert ff7["PresetName"] == "Custom" and Path(ff7["ImagePath"]).is_absolute()
    assert Path(ff7["ImagePath"]).is_file()
    assert (ff7["DisplayStartX"], ff7["DisplayStartY"], ff7["DisplayEndX"], ff7["DisplayEndY"]) == ("26", "2", "166", "106")
    assert not (gs / "SCUS-94164.ini").exists()         # disc set uses disc 1's serial only
    assert (gs / "SLUS-00594.ini").exists()              # m3u -> first disc serial
    assert (gs / "SLUS-01108.ini").exists() or not __import__("bezel_builder.identify.chd").identify.chd.available()


def test_existing_configs_backed_up_and_merged(engine, retroarch, duckstation):
    pre = retroarch.overrides_dir / "SwanStation" / "Crash Bandicoot (USA).cfg"
    pre.parent.mkdir(parents=True, exist_ok=True)
    pre.write_text('# mine\nvideo_shader = "crt.slangp"\ninput_overlay_enable = "false"\n')
    ini = duckstation.gamesettings_dir / "SCUS-94900.ini"
    ini.write_text("[GPU]\nResolutionScale = 5\n")
    pre_text, ini_text = pre.read_text(), ini.read_text()

    engine.apply(run(engine))
    o = cfgfile.ra_parse(pre.read_text())
    assert o["video_shader"] == "crt.slangp" and o["input_overlay_enable"] == "true"
    assert pre.read_text().startswith("# mine\n")
    assert cfgfile.ini_get_section(ini.read_text(), "GPU") == {"ResolutionScale": "5"}
    rec = engine.manifest.files[str(pre)]
    assert not rec.created and Path(rec.backup).read_text() == pre_text

    rep = engine.undo_all()
    assert pre.read_text() == pre_text and ini.read_text() == ini_text
    assert not rep.errors


def test_reapply_is_idempotent(engine, home):
    engine.apply(run(engine))
    snap = snapshot(home / ".var")
    counts = engine.apply(engine.plan())
    assert counts["written"] == 0 and snapshot(home / ".var") == snap


def test_undo_restores_everything(engine, home, roms):
    roms_before = snapshot(roms)
    tree_before = {p for p in snapshot(home) if not p.startswith(".local/share/bezel-builder")}
    engine.apply(run(engine))
    assert engine.manifest.files
    rep = engine.undo_all()
    assert not rep.errors and not engine.manifest.files
    tree_after = {p for p in snapshot(home) if not p.startswith(".local/share/bezel-builder")}
    assert tree_after == tree_before
    assert snapshot(roms) == roms_before                       # ROMs never touched
    assert not (home / ".var/app/org.libretro.RetroArch/config/retroarch/config/SwanStation").exists()


def test_undo_keeps_user_edits_made_after_apply(engine, retroarch):
    engine.apply(run(engine))
    p = retroarch.overrides_dir / "Snes9x" / "Super Mario World (USA).cfg"
    p.write_text(p.read_text() + 'video_shader = "my.slangp"\n')   # user edits our file later
    engine.undo_all()
    assert cfgfile.ra_parse(p.read_text()) == {"video_shader": "my.slangp"}


def test_choice_none_removes_previous_files(engine, retroarch):
    engine.apply(run(engine))
    p = retroarch.overrides_dir / "Snes9x" / "Super Mario World (USA).cfg"
    assert p.exists()
    g = next(g for g in engine.games if g.title == "Super Mario World (USA)")
    engine.set_choice(g, None, none=True)
    plan = engine.plan()
    assert str(p) in plan.stale
    engine.apply(plan)
    assert not p.exists()


def test_exact_fit_mode(engine, retroarch):
    engine.settings.fit_mode = "exact"
    engine.settings.resolution = "4k"
    engine.apply(run(engine))
    o = ra_override(retroarch, "Snes9x", "Super Mario World (USA)")
    assert o["aspect_ratio_index"] == "23"
    assert (o["custom_viewport_x"], o["custom_viewport_width"]) == ("520", "2800")
    assert "video_aspect_ratio" not in o


def test_never_writes_outside_home(engine, tmp_path):
    with pytest.raises(paths.UnsafePathError):
        paths.ensure_in_home(tmp_path / "outside.cfg")
    with pytest.raises(paths.UnsafePathError):
        paths.ensure_in_home(Path("/etc/retroarch.cfg"))


def test_no_core_no_assets(engine, retroarch):
    """Without an installed SNES core, nothing at all (not even images) is written for SNES games."""
    (retroarch.cores_dir / "snes9x_libretro.so").unlink()
    plan = run(engine)
    assert not [op for op in plan.ops if op.game.startswith("snes/")]
    assert plan.skipped["snes/Super Mario World (USA).sfc"] == "no installed RetroArch core for this system"


def test_no_cores_found_still_writes_for_all_supported_cores(engine, retroarch):
    for so in retroarch.cores_dir.glob("*.so"):
        so.unlink()
    plan = run(engine)
    assert any("No RetroArch cores found" in w for w in plan.warnings)
    cores = {op.path.parent.name for op in plan.ops if op.kind == "ra-cfg" and op.game.startswith("snes/")}
    assert {"Snes9x", "bsnes"} <= cores
    assert (engine.data_root / "last-apply.log").read_text().count("Skipped") >= 1


def test_libretro_directory_from_config(engine, retroarch, home):
    custom = home / "my-cores"
    custom.mkdir()
    (custom / "snes9x_libretro.so").write_bytes(b"")
    for so in retroarch.cores_dir.glob("*.so"):
        so.unlink()
    cfg = retroarch.config_file
    cfg.write_text(cfg.read_text() + f'libretro_directory = "{custom}"\n')
    from bezel_builder.writers.retroarch import installed_cores
    assert retroarch.cores_dir == custom and installed_cores(retroarch) == {"Snes9x"}


def test_dolphin_core_writes_both_runtime_names(engine, retroarch, roms):
    """dolphin_libretro's .info says "Dolphin" but it reports library_name "dolphin-emu" at runtime."""
    (roms / "gc").mkdir()
    (roms / "gc" / "Super Mario Sunshine (USA).rvz").write_bytes(b"\0")
    (retroarch.cores_dir / "dolphin_libretro.so").write_bytes(b"")
    (retroarch.info_dir / "dolphin_libretro.info").write_text('corename = "Dolphin"\n')
    from bezel_builder.sources.bezelproject import LocalSource
    from tests.conftest import FIX
    import shutil
    gcdir = engine.data_root.parent / "gcbezels/GC"
    gcdir.mkdir(parents=True)
    shutil.copy(FIX / "bezels/retroarch/overlay/GameBezels/SNES/Super Mario World (USA).png",
                gcdir / "Super Mario Sunshine (USA).png")
    engine.sources = {"theme": LocalSource(gcdir.parent, id="theme")}
    engine._indexes.clear()
    engine.scan()
    engine.match_all()
    plan = engine.plan(games=[g for g in engine.games if g.system.key == "gc"])
    cores = {op.path.parent.name for op in plan.ops if op.kind == "ra-cfg"}
    assert cores == {"dolphin-emu", "Dolphin"}


def _wii_setup(engine, retroarch, roms):
    import shutil
    from bezel_builder.sources.bezelproject import LocalSource
    from tests.conftest import FIX
    (roms / "wii").mkdir()
    (roms / "wii" / "Mario Kart Wii (USA) (En,Fr,Es).rvz").write_bytes(b"\0")
    (retroarch.cores_dir / "dolphin_libretro.so").write_bytes(b"")
    (retroarch.info_dir / "dolphin_libretro.info").write_text('corename = "Dolphin"\n')
    (retroarch.root / "retroarch-core-options.cfg").write_text(
        'dolphin_renderer = "vulkan"\ndolphin_efb_scale = "x3"\ndolphin_widescreen = "enabled"\n'
        'snes9x_overclock = "disabled"\n')
    wdir = engine.data_root.parent / "wiibezels/Wii"
    wdir.mkdir(parents=True)
    shutil.copy(FIX / "bezels/retroarch/overlay/GameBezels/SNES/Super Mario World (USA).png",
                wdir / "Mario Kart Wii (USA) (En,Fr,Es).png")
    engine.sources = {"theme": LocalSource(wdir.parent, id="theme")}
    engine._indexes.clear()
    engine.scan()
    engine.match_all()
    return [g for g in engine.games if g.system.key == "wii"]


def test_wii_games_switched_to_4_3_keeping_other_options(engine, retroarch, roms):
    games = _wii_setup(engine, retroarch, roms)
    counts = engine.apply(engine.plan(games=games))
    assert counts["errors"] == 0
    for core in ("dolphin-emu", "Dolphin"):
        opt = cfgfile.ra_parse((retroarch.overrides_dir / core / "Mario Kart Wii (USA) (En,Fr,Es).opt").read_text())
        assert opt["dolphin_widescreen"] == "disabled"
        assert opt["dolphin_renderer"] == "vulkan" and opt["dolphin_efb_scale"] == "x3"   # user's options kept
        assert "snes9x_overclock" not in opt                                            # other cores' not copied
    engine.undo_all()
    assert not (retroarch.overrides_dir / "Dolphin").exists()


def test_wii_4_3_can_be_turned_off(engine, retroarch, roms):
    games = _wii_setup(engine, retroarch, roms)
    engine.settings.dolphin_4_3 = False
    plan = engine.plan(games=games)
    assert not [op for op in plan.ops if op.path.suffix == ".opt"]
    assert [op for op in plan.ops if op.path.suffix == ".cfg" and op.kind == "ra-cfg"]


def test_turn_off_system_keeps_others_and_reverts_on_apply(engine, retroarch):
    engine.apply(run(engine))
    snes = retroarch.overrides_dir / "Snes9x" / "Super Mario World (USA).cfg"
    psx = retroarch.overrides_dir / "SwanStation" / "Crash Bandicoot (USA).cfg"
    assert snes.exists() and psx.exists()
    affected = engine.set_system_bezels("snes", enabled=False)
    assert affected and all(engine.matches[g.key].category == "none" for g in affected)
    assert all("turned off" in engine.matches[g.key].note for g in affected)
    plan = engine.plan()
    assert str(snes) in plan.stale and str(psx) not in plan.stale
    engine.apply(plan)
    assert not snes.exists() and psx.exists()                      # SNES removed, PS1 untouched
    engine.set_system_bezels("snes", enabled=True)
    engine.apply(engine.plan())
    assert snes.exists()


def test_bulk_no_bezel_and_reset(engine):
    engine.scan()
    engine.match_all()
    psx = [g for g in engine.games if g.system.key == "psx"][:3]
    engine.set_choice_many(psx, none=True)
    assert all(engine.matches[g.key].category == "none" for g in psx)
    engine.set_choice_many(psx, none=False)
    assert all(g.key not in engine.settings.choices for g in psx)
    assert all(engine.matches[g.key].category != "none" for g in psx)


def test_game_choice_wins_over_system_off(engine):
    engine.scan()
    engine.match_all()
    g = next(g for g in engine.games if g.title == "Super Mario World (USA)")
    entry = engine.matches[g.key].entry
    engine.set_system_bezels("snes", enabled=False)
    assert engine.matches[g.key].category == "none"
    engine.set_choice(g, entry)
    assert engine.matches[g.key].status == "manual"                 # the one game keeps its bezel
    other = next(x for x in engine.games if x.system.key == "snes" and x is not g)
    assert engine.matches[other.key].category == "none"
