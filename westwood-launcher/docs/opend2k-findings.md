# OpenD2K: answers to the brief's section 6

Checked against OpenD2K **0.0.4** (commit `08e11fc`, 2026-11-29), by reading the source and running a
Linux build of `d2k` (built from source here with SDL 3.4.20) headless and under Xvfb.

**Not checked against your disc.** `./vendor/` (and `vendor/disc/`) wasn't in the repo, so nothing here was
tested with your `.cue`/`.bin`. To check it, run `westwood-launcher opend2k identify <your.cue>`.

## Corrections to the brief

- **OpenD2K imports the original PC CD itself.** You don't need `bchunk`, `unshield`, `udisksctl` or
  a mount. `d2k --install-from-cd PATH` takes an `.iso`, a raw `.bin` (2352-byte MODE1 or MODE2 sectors), its
  `.cue`, a mounted disc, or a copied CD folder.
- **The CD's archive isn't a CAB.** `SETUP/SETUP.Z` is InstallShield **3** (DCL-compressed), which `unshield`
  can't read. OpenD2K has its own reader (`src/formats/is3.cpp`).
- **Multiplayer exists in 0.0.4.** It covers internet (lobby servers in 3 regions), LAN, co-op and replays. It
  makes no connections unless you open Main menu → Multiplayer. It's still a non-goal for the launcher.
- **The art packs are CC BY-NC-SA 4.0, not CC BY-SA.** That's what the 0.0.4 release manifest says. The
  exception is photo terrain, which is CC0. Personal use is fine.
- **There is no `--help`.** It prints "Ignoring unknown option --help" and starts the game. The flags are
  listed below.

## 1. Does OpenD2K accept original disc data? **Yes, the 1.0 PC CD, with no patch.**

`src/platform/cd_import.cpp` unpacks a full install from `SETUP.Z`: `DUNE` → `Dune 2000/` and `DUNE\Data` →
`Dune 2000/data`. It leaves out the Windows-only `API` WOLAPI files. It also copies the disc's `MISSIONS` →
`data/Missions`, `MUSIC` → `data/Music` and `MOVIES` → `Dune 2000/movies`. The result goes to
`<user dir>/GameData/Dune 2000 CD (<volume label>)/`, about 740 MB, and free space is checked first.

What runs on 1.0 data (docs/STATUS.md):
- the campaign, built from the `[AHO]nVm.MAP` + `.MIS` files
- skirmish
- the cutscenes

Upstream only tested the US English CD.

What the Gruntmods Edition (1.6.7) adds or changes, compared with the CD (docs/formats.md, compared byte for
byte):
- **v1.06 patch changes:** `DATA.R16/R8`, `bin/Templates.bin`, `TILEDATA.BIN`, `TECHPOS.BIN`, 35 `UI_DATA`
  files, 2 `UI_GFX` images, and `DUNE2000.DAT`.
- **Files only Gruntmods has:**
  - `Missions/*.ini` (campaign catalog and briefings)
  - `maps/MultiplayerMaps.ini`, so the skirmish list has names instead of file names
  - `maps/_SPAWN.MIS`
  - the language sets `GAMESFX<Lang>` and `FONT<Lang>`
- **Movies:** the Gruntmods `movies/` files are **0-byte placeholders**. The CD's VQAs are the real
  cutscenes.

So the CD alone is enough. If you want the Gruntmods extras too, import both:
1. Import the installer.
2. Import the CD, which gets its own GameData folder.
3. Point `--data` at the Gruntmods copy. The cutscenes then come from the Gruntmods cutscene installers
   (into `Movies/`) or from `--ps1`.

The launcher doesn't merge the two folders yet. Ask if you want the CD's `movies/` copied into the Gruntmods
folder.

**PC or PlayStation?** The launcher reads the image's ISO 9660 root:
- `SETUP/SETUP.Z` means the PC CD.
- `SYSTEM.CNF` means PlayStation, and it shows the boot serial.

A PlayStation image is stored and passed as `--ps1 IMAGE` at launch, for its cutscenes and its Russian speech.

## 2. Movie formats

- **PC VQA:** `src/formats/vqa.cpp` plays the CD's `.VQA` files from `Dune 2000/movies` and from `<user dir>/Movies`.
- **PlayStation STR:** `src/formats/ps1_str.cpp` plays them from a disc image given with `--ps1` (or the
  `ps1Image` settings key).

## 3. `settings.ini` keys

The file is flat `key=value` lines at `~/.local/share/OpenD2K/Dune 2000/settings.ini`.

- **Update check:** `artPackUpdateCheck=0`. It turns off **both** automatic checks: the app-update check
  against api.github.com and the art-pack manifest check. Both run only when Options opens, never at
  startup.
- **`firstRunArtPackAsked=1`:** skips the one-time welcome page that offers the art pack download.
- **Graphics preset:** `graphicsPreset=` is written **derived** from about 20 other keys (`activePreset()`), so
  writing that key alone doesn't switch presets. Use `--graphics-preset original|enhanced|3d|3d-classic`
  instead. It applies the preset's values, and the game saves them.
- **The game rewrites the whole file on every exit, from its own struct.** Unknown keys are dropped, and known
  values are kept (tested). The launcher's round-trip editor matters only for the moment between its edit and
  the next game start.
- **Every `d2k` run writes to the user folder,** even `--install-only` and even a failed one:
  - it can save `settings.ini`
  - it writes `opend2k.log`, rotating the old one to `opend2k.prev.log`

  So the launcher writes the offline keys **before** the first `d2k` run, and puts that write in the same
  plan it shows you.

## 4. Headless `--install-from`

It works with no display. `App::run()` unpacks before SDL video starts (tested with `env -i`, so no
`DISPLAY` and no `XDG_RUNTIME_DIR`).

- **Exit code:** 0 on success, 1 on failure.
- **Progress lines** on stderr: `  40%  123/456 files`.
- **Result lines:**
  - `Unpacked N files (X MB) in S s -> <data dir>`
  - `Using the existing copy <data dir>`, when a `.d2k-extracted` marker matches
  - `Added N cutscene files ... to <movies dir>`
  - `Install from X failed: <reason>`
- **Flags:**
  - `--install-only` exits after unpacking. Without it, the game starts.
  - `--game-data-root DIR` unpacks under DIR and leaves `dataDir` in settings.ini alone. The launcher passes
    `<user dir>/GameData`, which is the default location anyway. It then stores the data folder itself and
    passes `--data`.

## 5. CLI flags (src/platform/options.cpp)

**Ones the launcher uses or might use:**
- `--data DIR`
- `--install-from FILE`
- `--install-from-cd PATH`
- `--install-only`
- `--game-data-root DIR`
- `--user-dir DIR`: all user data in DIR (portable mode)
- `--graphics-preset original|enhanced|3d|3d-classic`
- `--graphics original|enhanced|3d`
- `--ps1 IMAGE`
- `--art-pack NAME`
- `--artpack-dir DIR`
- `--mute`
- `--window WxH`
- `--resolution auto|native|WxH`
- `--safe-mode`
- `--language`, `--text-language`, `--voices-language`, `--movies-language`

**Debug and test flags:**
- `--smoke`, `--screenshot`, `--simtest`, `--frames`, `--map`, `--load`
- `--update-check` and `--artpack-check`/`--artpack-install`: blocking network calls
- `--http-get URL OUT`

There are about 60 multiplayer flags (`--host`, `--join`, `--server`, `--room`, ...). docs/STATUS.md
"Run" describes most flags.

## 6. Does 3D need the art pack? **Yes.**

The 3D preset is offered only when some `artpacks/<name>/` has a `pack.ini` **and** `models/` and `DATA/`
folders (`ArtPack::threeDPack`, case-insensitive). Without one, the preset is greyed out in the game, and the
launcher refuses `preset 3d`.

The pack zip holds `opend2k-redesign/pack.ini`, so it unpacks to `artpacks/opend2k-redesign/`. Other
layouts are accepted too:
- `artpacks/<name>/pack.ini`
- one deeper folder that holds a `pack.ini`

The optional 3D extras have no `pack.ini`, and each zip is one `<name>/` folder:
- reimagined models
- photo terrain
- ground clutter

Folders starting with `.` are ignored by the game, so the launcher stages its unpack in `.install-<name>`.

**Vulkan:** 3D goes through SDL_GPU, which uses Vulkan on Linux. Without a GPU backend the game logs "GPU
renderer unavailable ... using the default renderer (no 3D mode)" and runs 2D on OpenGL (seen under Xvfb).
The launcher warns before 3D when it finds no `libvulkan.so.1` or no ICD manifest.

## 7. "Common install locations"

The search order (docs/STATUS.md, docs/building.md):
1. `--data`
2. the `dataDir` in settings
3. next to the executable, and a few parent folders (`Dune 2000/data`, `data`, `game/Dune 2000/data`)
4. `game/Dune 2000/data` under the current folder
5. `~/Games/Dune 2000`
6. the Wine prefix (`$WINEPREFIX` or `~/.wine`): `drive_c/Program Files (x86)/Dune 2000`, `drive_c/Games/Dune 2000`
7. the newest finished copy in `<user dir>/GameData`

Inside the AppImage, step 3 looks inside the read-only mount, which is harmless. The launcher always passes
`--data` once something is imported, so it never competes with this search.

## 8. Cutscene installers

They use the same `--install-from` flag. OpenD2K recognises a movies-only installer by its content, and the
VQAs go to `<user dir>/Movies/` whatever the data source. The launcher does the same: `opend2k import <cutscene
installer>.exe`.

## 9. Network calls

**HTTP** (libcurl, loaded with `dlopen`; without it there is simply no HTTP):
- `src/platform/app_update.cpp`: GitHub releases API, when Options opens, if `artPackUpdateCheck=1`.
- `src/platform/artpack_download.cpp`:
  - the manifest check, on the same switch
  - the zip download, only when you press Download
  - the `--http-get` debug flag

**Browser links** (`SDL_OpenURL`), on button press only: the Gruntmods pages and the release pages.

**Multiplayer** (`src/net/`): UDP on port 47100, LAN discovery, and the internet lobby and relay. Only when
you open the Multiplayer menu.

**Downloads folder watch:** local only. On the data page it lists `~/Downloads` every 2 s, looking for a
Gruntmods installer.

With `artPackUpdateCheck=0`, and without opening Multiplayer or pressing a Download button, the game makes
no network connections.
