# Bezel Builder: Research Notes

Everything below was checked against real repos and source code (research date 2026-11-27), not recalled from memory. Source pointers are listed in each section.

| Source | Revision inspected |
|---|---|
| `thebezelproject/bezelproject-PSX`, `bezelprojectSA-PSX`, `-SNES`, `-GBA`, `BezelProject` | `master` HEAD |
| `libretro/RetroArch` | `master` (0194f83) + tags `v1.19.1`, `v1.22.2` (latest stable) |
| `libretro/libretro-core-info` | `master` |
| `flathub/org.libretro.RetroArch` | `master` |
| `stenzek/duckstation` | `master` (030a617, 2026-11-27) |
| `dragoonDorise/EmuDeck` | `main` (d181675, 2026-11-26) |

---

## 1. Bezel Project repo layout

**Repos.** There is one repo per system and style:
- `github.com/thebezelproject/bezelproject-<System>` is the "Theme" style (game art).
- `github.com/thebezelproject/bezelprojectSA-<System>` is the "System Artwork" style (console branding plus box and disc art).

**SA is *not* a system-level fallback.** It is an alternative *per-game* art style with the same filenames and nearly the same coverage (PSX: 8550 vs 8551 games). Both styles are full sets.

The installer script (`BezelProject/bezelproject.sh`) clones the repo and `cp -r retroarch/` into `/opt/retropie/configs/all/`. The `<System>` names it uses are: `Amiga AmstradCPC AppleII Arcadia2001 Atari2600 Atari5200 Atari7800 Atari800 AtariJaguar AtariLynx AtariST Atomiswave C64 CD32 CDTV ColecoVision Dreamcast FDS Famicom FMTownsMarty GB GBA GBC GC GCEVectrex GameGear Intellivision MAME MSX MSX2 MasterSystem MegaDrive N64 NDS NES NGP NGPC Naomi PCE-CD PCEngine PSX SFC SG-1000 SNES Saturn SCV Sega32X SegaCD SuperGrafx TG-CD TG16 TRS-80 Videopac Virtualboy Wii WonderSwan WonderSwanColor X68000 ZX81 ZXSpectrum`. SA also has `Pico` but no `Naomi`.

**Tree** (PSX example):
```
retroarch/
  config/<Core Name>/<Game>.cfg              # one copy per core, identical content
      (PSX cores: Beetle PSX, Beetle PSX HW, PCSX-ReARMed, PCSX ReARMed [NEON], SwanStation)
  overlay/GameBezels/PSX/<Game>.png          # the bezel, 1920x1080 RGBA
  overlay/GameBezels/PSX/<Game>.cfg          # overlay descriptor
  overlay/Sony-PlayStation.png               # SYSTEM FALLBACK bezel
  overlay/Sony-PlayStation.cfg
```

**File contents** (verbatim):
```ini
# config/Beetle PSX HW/Final Fantasy VII (USA) (Disc 1).cfg
input_overlay = "/opt/retropie/configs/all/retroarch/overlay/GameBezels/PSX/Final Fantasy VII (USA) (Disc 1).cfg"

# overlay/GameBezels/PSX/Final Fantasy VII (USA) (Disc 1).cfg
overlays = 1
overlay0_overlay = "Final Fantasy VII (USA) (Disc 1).png"
overlay0_full_screen = true
overlay0_descs = 0
```

**Consequences for us:**
- The shipped game `.cfg`s hardcode RetroPie absolute paths, so they are **useless as-is**. We generate our own overrides and only consume the PNGs (plus their filenames as the match index).
- **Naming is No-Intro / Redump**, with region and disc tags kept: `Final Fantasy VII (USA) (Disc 1)`, `... (Spain) (Disc 1) (Rev 1)`, `2048 (World) (Aftermarket) (Unl)`. PSX uses Redump names; cartridge systems use No-Intro.
- **Multi-disc** games have one PNG per disc, but the blobs are deduplicated. PSX has 8550 PNG names but only 4197 unique blobs, so we can cache by blob SHA and avoid duplicate downloads.
- **System fallback** is the top-level `overlay/<Vendor-System>.png` in the same repo (e.g. `Sony-PlayStation.png`, `Nintendo-Game-Boy-Advance.png`). RetroPie applies it as the system-wide `input_overlay`. The script's list of these names lives in `show_bezel()`.
- RetroPie's own installer strips `aspect_ratio` and `custom_viewport` lines and sets `input_overlay_opacity = 1.0`. In other words, the art is designed for the default "4:3 full height, centered" viewport on a 16:9 screen.

**Bezel geometry.** I measured this on real PNGs by scanning the alpha channel from the centre outwards:

| PNG | Size | Transparent "screen" hole |
|---|---|---|
| PSX FF7 (USA) Disc 1, Theme | 1920x1080 | x 259–1659, y 20–1059 (≈1401×1040, aspect 1.347) |
| PSX FF7, SA | 1920x1080 | x 258–1662, y 16–1061 |
| PSX system fallback | 1920x1080 | x 258–1661, y 18–1061 |
| GBA system fallback | 1920x1080 | x 163–1756, y 0–1079 (≈3:2) |

Holes differ slightly per image and have rounded CRT corners. So we **detect the hole per PNG** (bounding box of the transparent region that contains the centre) rather than assuming 4:3.

**Download strategy.** Cloning a whole system repo means gigabytes (PSX has about 4.2k unique 200 KB–1 MB PNGs). Instead:
- **Index.** Get the file list per system and cache it as JSON. Two ways: the GitHub trees API (`/repos/thebezelproject/bezelproject-PSX/git/trees/master?recursive=1`, which is about 60k entries and under the 100k truncation limit), or a list prebuilt at release time and bundled in the AppImage (filenames only).
- **Fetch.** Download only the matched PNGs (plus the system fallback) via `https://raw.githubusercontent.com/thebezelproject/<repo>/master/<path>`. Verified: HTTP 200, 207,600 bytes for FF7.
- **Cache.** Store under `~/.local/share/bezel-builder/cache/`. Later runs are fully offline.

---

## 2. RetroArch per-game overrides

**Path rule** (from `configuration.c: config_load_override()` and `runloop.c: runloop_content_basename()`):
```
<config_dir>/<library_name>/<game_name>.cfg     # game override
<config_dir>/<library_name>/<content_dir>.cfg   # content-directory override
<config_dir>/<library_name>/<library_name>.cfg  # core override
```
- `config_dir` for the EmuDeck Flatpak is `~/.var/app/org.libretro.RetroArch/config/retroarch/config/`. This is confirmed by EmuDeck's `RetroArch_coreConfigFolders`.
- `game_name` is the content file's basename with the **last extension stripped**, so `Final Fantasy VII (USA) (Disc 1).chd` becomes `Final Fantasy VII (USA) (Disc 1)`.
  - For an `.m3u` it is the m3u's stem.
  - For `.zip`/`.7z` it is the archive's stem (archive basename handling is in `runloop_path_set_basename_to_archive`).
  - The ROM's folder doesn't matter, only its filename.
- `library_name` is the core's runtime `retro_system_info.library_name`. It is **not** the `.so` filename.

**Load order.** Core, then content-dir, then game; each layer is applied on top of the previous one.

⚠️ **EmuDeck already writes content-dir overrides** that touch overlay keys (`emuDeckRetroArch.sh: RetroArch_psx_bezelOn`, written to `config/Beetle PSX HW/psx.cfg`):
```
input_overlay = ".../overlays/pegasus/psx.cfg"
input_overlay_scale_landscape = "1.060000"
input_overlay_aspect_adjust_landscape = "0.100000"
aspect_ratio_index = "0"
```
If our game override doesn't set those keys, EmuDeck's scale and aspect values will bleed into our bezel. **Our writer must explicitly set every overlay layout key** (listed below). We never touch EmuDeck's files.

**EmuDeck's global `retroarch.cfg` relevant defaults:**
- `auto_overrides_enable = "true"`, which is required for overrides to load at all. We check it and warn if it's false.
- `input_overlay_enable = "false"` and `input_overlay_opacity = "0.700000"`. We must set enable = true and opacity = 1.0 per game.
- `aspect_ratio_index = "22"` (Core), `video_scale_integer = "false"`, `video_driver = "vulkan"`.
- `libretro_info_path = ~/.var/app/org.libretro.RetroArch/config/retroarch/info`.

**Keys we write.** All of these exist in v1.19.1, v1.22.2 (latest stable) and master:
```ini
input_overlay_enable = "true"
input_overlay = "<abs path>/<Game>.cfg"        # an overlay descriptor .cfg, not the PNG
input_overlay_opacity = "1.000000"
input_overlay_hide_in_menu = "true"
input_overlay_auto_scale = "false"
input_overlay_scale_landscape = "<s>"
input_overlay_aspect_adjust_landscape = "0.000000"
input_overlay_x_offset_landscape = "<dx>"
input_overlay_y_offset_landscape = "<dy>"
input_overlay_x_separation_landscape = "0.000000"
input_overlay_y_separation_landscape = "0.000000"
aspect_ratio_index = "<20 or 23>"
video_aspect_ratio = "<hole_w/hole_h>"          # adaptive mode
custom_viewport_x/_y/_width/_height = ...       # exact mode
video_scale_integer = "false"
```

**`aspect_ratio_index` enum** (`gfx/video_defines.h`, identical in v1.19.1 and v1.22.2):
- `20 = CONFIG` (uses `video_aspect_ratio`)
- `22 = CORE`
- `23 = CUSTOM` (uses `custom_viewport_*`, in absolute pixels)
- `24 = FULL`

**Two fit modes** (my recommendation: Adaptive as the default).
1. **Adaptive (resolution-independent).**
   - Set `aspect_ratio_index = 20` and `video_aspect_ratio = hole aspect`, so the game draws full-height and centred.
   - Then scale the *overlay* so its hole matches: `s = 1080 / hole_h`, with offsets `dx = -(hole_cx - 0.5)·s` and `dy = +(hole_cy - 0.5)·s` (y is sign-inverted in RA).
   - This works because `input_overlay.c: input_overlay_scale()` scales about the overlay centre and offsets are normalized screen units.
   - It works at any 16:9 resolution and survives Gamescope changing the output size. The cost is that the outer ~2–4% of the bezel art is cropped (FF7: s ≈ 1.038).
2. **Exact.** `aspect_ratio_index = 23` plus `custom_viewport_*` computed from the hole at the target resolution. This is pixel-perfect but tied to one output resolution, and wrong if Gamescope or a TV changes it.

On non-16:9 displays (e.g. a 16:10 Steam Deck) a `full_screen` overlay stretches. Phase 3 can compensate with `input_overlay_aspect_adjust_landscape`.

**Which core folder(s).** EmuDeck installs many cores; its PSX bezel functions target `Beetle PSX HW`, `Beetle PSX` and `SwanStation`. Since we must not read frontend config to learn which core ES-DE launches, we:
1. List installed cores in `~/.var/app/org.libretro.RetroArch/config/retroarch/cores/*.so`.
2. Read each core's `corename` from `.../retroarch/info/<core>.info`.
3. Write the game override into **every installed core folder that supports the system**. These are cheap, inert files, and switching cores in any frontend keeps working.

`corename` (from `.info`) equals the runtime `library_name` for every core we care about. I verified this from libretro-core-info:

> mednafen_psx_hw→`Beetle PSX HW`, mednafen_psx→`Beetle PSX`, swanstation→`SwanStation`, pcsx_rearmed→`PCSX-ReARMed`, snes9x→`Snes9x`, bsnes→`bsnes`, bsnes_hd_beta→`bsnes-hd beta`, mesen-s→`Mesen-S`, mgba→`mGBA`, gambatte→`Gambatte`, sameboy→`SameBoy`, gearboy→`Gearboy`, genesis_plus_gx→`Genesis Plus GX`, genesis_plus_gx_wide→`Genesis Plus GX Wide`, picodrive→`PicoDrive`, blastem→`BlastEm`, nestopia→`Nestopia`, fceumm→`FCEUmm`, mesen→`Mesen`, mupen64plus_next→`Mupen64Plus-Next`, parallel_n64→`ParaLLEl N64`, flycast→`Flycast`, mednafen_pce(_fast)→`Beetle PCE (Fast)`, mednafen_supergrafx→`Beetle SuperGrafx`, mednafen_saturn→`Beetle Saturn`, kronos→`Kronos`, yabasanshiro→`YabaSanshiro`, mednafen_ngp→`Beetle NeoPop`, mednafen_wswan→`Beetle WonderSwan`, mednafen_vb→`Beetle VB`, mednafen_lynx→`Beetle Lynx`, handy→`Handy`, stella→`Stella`, a5200→`a5200`, atari800→`Atari800`, prosystem→`ProSystem`, virtualjaguar→`Virtual Jaguar`, gearsystem→`Gearsystem`, bluemsx→`blueMSX`, fbneo→`FinalBurn Neo`, mame2003_plus→`MAME 2003-Plus`, mame→`MAME`, melonds→`melonDS`, melondsds→`melonDS DS`, desmume→`DeSmuME`, opera→`Opera`, puae→`PUAE`, o2em→`O2EM`, freeintv→`FreeIntv`, px68k→`PX68k`, fuse→`Fuse`, 81→`81`.

We bundle this table as a fallback for when `.info` files are missing.

**Where bezel images live.** The RetroArch Flatpak manifest has `--filesystem=host`, so it can read `~/.local/share/bezel-builder/`. To survive users who tighten permissions with Flatseal, we store the generated overlay `.cfg` and `.png` under `~/.var/app/org.libretro.RetroArch/config/retroarch/overlays/bezel-builder/<System>/`. That directory is always readable by the Flatpak and is still inside `$HOME`.

---

## 3. DuckStation border overlay

**Per-game is supported natively.** Verified in source:
- `settings.cpp`: `Settings::BORDER_OVERLAY_SECTION_NAME = "BorderOverlay"`.
- `video_presenter.cpp: LoadOverlaySettings()` reads it through `Core::GetStringSettingValue()`.
- That goes through the `LayeredSettingsInterface`, whose `LAYER_GAME` is the per-game INI (`core.cpp`).
- The Big Picture UI exposes Border Overlay while `IsEditingGameSettings()` is true (`fullscreenui_settings.cpp`).

**Keys:**
```ini
[BorderOverlay]
PresetName = Custom            ; REQUIRED; ImagePath etc. are ignored unless this is "Custom"
ImagePath = /abs/path/bezel.png ; must be ABSOLUTE (relative = treated as a preset name)
DisplayStartX = 259            ; game rect, in the IMAGE's own pixel coordinates
DisplayStartY = 20
DisplayEndX = 1660
DisplayEndY = 1060
AlphaBlend = false             ; true only if the hole is semi-transparent
DestinationAlphaBlend = false
```

**Placement semantics** (`video_presenter.cpp`, around line 640):
- The image is aspect-fit (`rfit`) into the window.
- The display rect is scaled by the same factor.
- The game is drawn aspect-correct *inside* that rect.

This is **resolution-independent**, so DuckStation needs no per-resolution maths. The rect is a hole-bbox detection on the PNG. The bundled `psx.yml` preset (`displayStartX: 990 ... displayEndY: 1655`) confirms the same format.

**Per-game file location** (`system.cpp: GetGameSettingsPath()`):
- The file is `<DataRoot>/gamesettings/<SERIAL>.ini`, where SERIAL is sanitized, e.g. `SCUS-94163.ini`.
- The folder is overridable via `[Folders] GameSettings = …` in `settings.ini`.
- **Multi-disc:** DuckStation always uses the **first disc's serial** of the disc set (looked up in `discsets.yaml`). The exception is when that INI sets `[Main] UseSeparateConfigForDiscSet = true`. So for FF7 we write only `SCUS-94163.ini`, which covers all three discs.
- Per-game settings only apply when `[Main] ApplyGameSettings` is true, which is the default. We check it and warn otherwise.
- **Writing safely:** if `<SERIAL>.ini` already exists (the user has per-game settings), we back it up, then update **only** the `[BorderOverlay]` section and keep everything else.

**DataRoot detection on Linux** (`core.cpp: SetDataRoot()`), in priority order:
1. A portable install: `portable.txt` or `settings.ini` next to the AppImage, where `$APPIMAGE` gives the real location. For EmuDeck that's `~/Applications/DuckStation.AppImage`.
2. If `$XDG_CONFIG_HOME` is set: `$XDG_CONFIG_HOME/duckstation`. Note it is the *config* home, not data home. In the Flatpak this resolves to `~/.var/app/org.duckstation.DuckStation/config/duckstation`.
3. Otherwise `~/.local/share/duckstation`. This is EmuDeck's case: `DuckStation_configPath="$HOME/.local/share/duckstation"`.

**AppImage or Flatpak under EmuDeck?** EmuDeck currently installs **the AppImage** (`DuckStation_emuType=AppImage`, `$emusFolder/DuckStation.AppImage`), and it actively migrates old Flatpak installs to the AppImage. We detect each candidate root by the presence of its `settings.ini` and support all three.

**Licensing note.** DuckStation's repo is CC BY-NC-ND 4.0. We **do not bundle** `gamedb.yaml` or `discsets.yaml`. Instead we download them from `raw.githubusercontent.com/stenzek/duckstation/master/data/resources/` at runtime into our cache, the same way we fetch bezels.

---

## 4. PS1 game identification

**DuckStation's serial algorithm** (`system.cpp: GetGameDetailsFromImage()`):
1. Read `SYSTEM.CNF` from the ISO9660 filesystem of track 1.
2. Take the `BOOT = cdrom:\SLUS_007.00;1` executable name.
3. Strip the path and `;1`, remove `.`, turn `_` into `-`, and uppercase. The result is `SLUS-00700`.
4. The gamedb can then remap via hash or `codes:` aliases to the canonical `serial`.

**Bonus.** gamedb entries carry `saveName`, which is the **Redump name**: `SCUS-94163 → "Final Fantasy VII (USA) (Disc 1)"`. 10,082 of 10,638 entries have one. That is exactly the Bezel Project filename, so on PS1 a serial yields an **exact** bezel match even when the ROM file is renamed arbitrarily.

**Resolution chain** (fastest and most reliable first):
1. **DuckStation `cache/gamelist.cache`** if present. Binary, signature `0x45434C48`, version `41`. Entries are `u8 type, u8 region, str path, str serial, …`. We parse it only when the version matches exactly, otherwise skip. This is free and authoritative for anything the user has already scanned in DuckStation.
2. **Read the disc header ourselves:**
   - `.cue/.bin`: parse the cue, take the first data track's file and mode, then compute the sector user-data offset: MODE2/2352 → 24, MODE1/2352 → 16, 2048 → 0. Read the PVD at LBA 16, walk the root directory to `SYSTEM.CNF`, and parse `BOOT`. The same applies to `.iso` and `.img`.
   - `.chd`: needs hunk decompression with LZMA, zlib, FLAC or Huffman. **There is no usable Python CHD library on PyPI** (I checked: `chd` and `pychd` are unrelated packages). Plan: compile **libchdr** (BSD-3) into the AppImage and call it through a ~60-line `ctypes` wrapper, then read sectors 16+ the same way.
   - `.pbp` (PSP eboot): read the `PARAM.SFO` at the offset in the PBP header, key `DISC_ID` (e.g. `SLUS00700`), and normalize to `SLUS-00700`.
   - `.m3u`: resolve the first listed disc and use its serial. ES-DE-style "`Game.m3u/`" *directories* are handled too.
3. **Filename fallback:** match the ROM stem against gamedb `saveName`, then `name`. This covers Redump-named sets when header reading fails, e.g. libchdr missing in a dev environment.

**Multi-disc handling:**
- **RetroArch** keys overrides by launched filename. If the user launches an `.m3u`, we write one override named after the m3u (bezel = disc 1's art). If they launch discs directly, we write one per disc file. Bezel Project has per-disc PNGs anyway, deduplicated by blob.
- **DuckStation** keys by the first-disc serial. We map any disc to disc 1 via `discsets.yaml` and write a single INI.
- The scanner groups `(Disc N)` files and the m3u that references them into one "game" in the UI, so the user sees FF7 once, not four times.

---

## Decisions I'd like your call on

1. **RetroArch fit mode default:** **Adaptive** (resolution-independent, crops ~2–4% of bezel edge) or **Exact** (pixel-perfect `custom_viewport`, tied to one output resolution). I recommend Adaptive by default, with Exact as a per-machine option. Gamescope on the HTPC is the main reason.
2. **Art style default:** Theme (`bezelproject-*`) or SA (`bezelprojectSA-*`). I'd default to Theme and show the SA image as a one-click alternative per game in the GUI.
3. **libchdr inside the AppImage** (a small C build step in `build-appimage.sh`). The alternative is no CHD header reading, relying on DuckStation's cache plus filename lookup. I recommend bundling it.
4. **Tech stack:** no pushback on Python + PySide6 + rapidfuzz + Pillow. For packaging I'd pick **python-appimage**, since it's pip-install into a manylinux Python and simpler than appimage-builder for a pure-wheel app. I'd also strip unused Qt modules to keep the AppImage around 120 MB.

---

## Addendum: RetroDECK (verified 2026-11-28)

Sources: `RetroDECK/RetroDECK` (5f258d8: `net.retrodeck.retrodeck.yml`, `functions/global.sh`,
`config/retrodeck/retrodeck.json`) and `RetroDECK/components` (fcd0d72: `retroarch/component_prepare.sh`,
`retroarch/component_functions.sh`, `duckstation/component_prepare.sh`).

- RetroDECK is one Flatpak (`net.retrodeck.retrodeck`) that bundles RetroArch, DuckStation, ES-DE and more.
  Inside it `XDG_CONFIG_HOME` is `~/.var/app/net.retrodeck.retrodeck/config`, so:
  - RetroArch config is `~/.var/app/net.retrodeck.retrodeck/config/retroarch/retroarch.cfg` (overrides in `config/`).
  - DuckStation data root is `~/.var/app/net.retrodeck.retrodeck/config/duckstation/` (`settings.ini`, `gamesettings/`).
- RetroDECK's own folder settings are in `config/retrodeck/retrodeck.json` → `paths.roms_path`, `paths.rd_home_path`
  (older installs: `retrodeck.cfg` with `rdhome=` / `roms_folder=`). The ROM folder can be on an external drive
  (`/run/media/...`). This is how Bezel Builder ties a ROM folder to its RetroDECK install.
- `libretro_directory` / `libretro_info_path` are set to `/app/retrodeck/components/retroarch/rd_extras/cores`,
  a path *inside* the Flatpak. On the host that's `<flatpak install>/app/net.retrodeck.retrodeck/current/active/files/...`
  (`~/.local/share/flatpak` or `/var/lib/flatpak`). Bezel Builder translates `/app`, `/var/config`, `/var/data`.
- Finish-args include `--filesystem=host`, so files Bezel Builder writes under the home folder (overlay images,
  overlay .cfg) are readable by RetroDECK's RetroArch and DuckStation.
- RetroDECK ships its own DuckStation build (`RetroDECK/Duckstation`, tag `preview`); whether that build has the
  border-overlay feature is unverified. Older DuckStation builds simply ignore the `[BorderOverlay]` section.

---

## Addendum: Dolphin (GameCube / Wii) (verified 2026-11-29)

Sources: `dolphin-emu/dolphin` (89799f7), `libretro/dolphin` (a91b1d3), `libretro/libretro-core-info`,
`thebezelproject/bezelproject-GC` / `-Wii`.

- **Standalone Dolphin can't show a bezel.** It has no border/overlay/bezel setting (`Core/Config/GraphicsSettings.cpp`),
  and post-processing shaders only get the game frame (`PostProcessing.cpp` binds `samp0`/`samp1` to the source
  texture; there's no way to load an external image). Graphics mods change the game's own draw calls, not the screen.
- **RetroArch's Dolphin core works like every other core.** RetroArch draws the overlay.
- **Core name:** `dolphin_libretro.info` has `corename = "Dolphin"`, but the core reports
  `library_name = "dolphin-emu"` at runtime (`Source/Core/DolphinLibretro/Main.cpp:200`), and RetroArch names the
  override folder after the runtime name. The Bezel Project's GC/Wii packs use `Dolphin` (older builds) plus
  `Ishiiruka`. Bezel Builder writes `dolphin-emu` *and* `Dolphin`.
- **Bezel art:** GC 1,717 / Wii ~4,570 game bezels (both styles) plus `Nintendo-GameCube` / `Nintendo-Wii` fallbacks.
  Every one measured has a **4:3** screen opening (~1404x1044).
- **Wii widescreen:** the core option `dolphin_widescreen` ("Widescreen (Wii)", SYSCONF) defaults to `enabled`, so
  Wii games render 16:9 and would be squeezed into the 4:3 opening. Bezel Builder writes a per-game options file
  `config/<core>/<rom>.opt` with `dolphin_widescreen = "disabled"`. RetroArch uses a game's `.opt` *instead of* the
  normal core options, so the file is seeded with the user's current `dolphin_*` options (per-core `.opt`, else
  `retroarch-core-options.cfg`) to keep them. This is optional (Settings → Matching).
- GameCube: the widescreen hack (`dolphin_widescreen_hack`) is off by default, so games are 4:3 and need nothing.
- In RetroDECK / ES-DE, the GameCube and Wii systems default to standalone Dolphin; choose the RetroArch Dolphin
  core as the alternative emulator to get bezels.
