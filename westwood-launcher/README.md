# westwood-launcher

A personal, offline launcher for open-source rebuilds of Westwood games, on Fedora. It's one Rust
workspace with a shared core and one profile per game. The first profile is **OpenD2K** (Dune 2000). The RA2 / VERA20K
profile comes later.

No game files are bundled, and nothing is downloaded.

Milestones 1 to 3 are done: the shared core, an OpenD2K command-line front end, the GUI, and the AppImage with its offline archive.
[docs/opend2k-findings.md](docs/opend2k-findings.md) lists what was verified in OpenD2K's source.

```
crates/core/      round-trip INI editing, change plans (shown before anything is written),
                  copying with progress, process launch with log capture, XDG paths
crates/game-d2k/  OpenD2K profile: source detection (PC CD / PS1 / installer / folder),
                  import, settings.ini, art packs, Vulkan check, launch arguments
crates/cli/       `westwood-launcher opend2k ...` (milestone 1)
crates/gui/       `westwood-launcher-gui`: egui window with a first-run wizard (milestone 2)
packaging/        offline archive + AppImage scripts (milestone 3)
```

## AppImage and offline archive

**Using it needs no terminal.** Run the AppImage, choose your disc in the window, press **Download the
3D art** (about 1 GB, from OpenD2K's GitHub release), and press Play. The art pack zips are checked
against the release's SHA-256 and kept in `~/.local/share/westwood-launcher/offline-archive/` as the
offline backup, so they're downloaded only once. Nothing else ever goes online.

**Add to Steam** puts "Dune 2000" in your Steam library with its own art; Steam's Play then goes straight
into the game (`AppImage --play`). Steam is closed while its shortcut list is written and started again.

**Building it** (only if you change the code):

Two steps, and only the first needs the internet:

```sh
packaging/fetch-offline-archive.sh   # once, online: ~1.1 GB into offline-archive/
packaging/build-appimage.sh          # offline from then on: dist/OpenD2K-Launcher-*.AppImage (~65 MB)
```

**`offline-archive/opend2k-<version>/`** is the backup of everything OpenD2K would otherwise download:
- the official Linux release tarball
- the release's `artpack-manifest.json`
- every art pack it lists: the redesign pack, the 3D Reimagined models, photo terrain, ground clutter and the Russian AI voices
- a `SHA256SUMS` file

The art pack zips are checked against the SHA-256 sums in the manifest, and the game tarball against a
pinned sum. Running the script again only fetches what's missing or damaged. `offline-archive/tools/` holds
`appimagetool` and the AppImage runtime, so building needs no network either.

**The AppImage** contains the launcher and the official OpenD2K build, unchanged. It needs glibc 2.38 or
newer, the same as OpenD2K itself (Fedora 39 or later). The launcher is linked against an older glibc with
`cargo-zigbuild` (`pip install ziglang && cargo install cargo-zigbuild`) so it never raises that floor.
The art packs are **not** inside it.

Keep the archive next to the AppImage:

```
~/Games/OpenD2K/
  OpenD2K-Launcher-0.1.0-opend2k-0.0.4-x86_64.AppImage
  offline-archive/
```

The launcher finds the archive there, or under Advanced → Offline archive. It installs packs from it with
**Install** or **Install everything for 3D**, or from the command line with `cli opend2k artpack install-archived --3d`.
Each zip's SHA-256 is checked before anything is unpacked. Packs go exactly where OpenD2K's own download
would put them, with the same `installed.ini`, so the game's Art pack page sees them as installed and up to date.

**Running it:**
- `OpenD2K-Launcher-*.AppImage`: the window
- `… FILE`: import that file
- `… cli opend2k status`: the command line
- `… d2k ARGS`: OpenD2K directly

## The window

`westwood-launcher-gui` opens a four-step wizard on the first run:
1. **Game data:** a disc image or installer, or a folder.
2. **Cutscenes:** optional; already included when the data came from the PC CD.
3. **Art pack:** optional.
4. **Graphics preset:** Original, Enhanced, or 3D. 3D is greyed out until a 3D art pack is installed, and
   you get a warning first if no Vulkan driver is found.

After that it opens the main window, with **Play**, the same import buttons, the preset picker and an
Advanced section (path to `d2k`, OpenD2K's folder, copying installed folders or using them in place).

- **Plans before changes:** anything that writes into OpenD2K's folder is first shown as a plan in a
  dialog. Enter applies it and Esc cancels.
- **Opening files:** the file picker runs inside the window, so there's no portal and no zenity. You can
  also drop a file on the window, or run `westwood-launcher-gui FILE`. A `.zip` is treated as an art pack,
  anything else as game data.
- **Running work:** imports and the game run in the background, with a progress bar and a log panel. If
  the game exits with an error, a dialog shows its last 50 lines.

## Command line

```sh
westwood-launcher opend2k identify ~/Games/Dune2000.cue   # PC CD? PlayStation? installer? folder?
westwood-launcher opend2k import   ~/Games/Dune2000.cue   # shows the plan, asks before doing it
westwood-launcher opend2k import   "Dune 2000 Gruntmods Edition 1.6.7.exe"
westwood-launcher opend2k import   Dune_2000_English_Cutscene_Installer_1.1_Silent.exe
westwood-launcher opend2k import   ~/old/Dune\ 2000 [--in-place]  # copied into GameData by default
westwood-launcher opend2k import   ps1-dune2000.cue       # PlayStation cutscenes, passed as --ps1
westwood-launcher opend2k artpack import OpenD2K-art-pack-0.0.4.zip
westwood-launcher opend2k artpack archive                # what the offline archive holds
westwood-launcher opend2k artpack install-archived --3d  # or --all, or pack names
westwood-launcher opend2k preset   enhanced               # original | enhanced | 3d | game
westwood-launcher opend2k offline                         # turn off the update checks (done before
                                                          # the first d2k run anyway)
westwood-launcher opend2k status
westwood-launcher opend2k launch [-- extra d2k flags]
```

**Confirmations:** every command that writes into OpenD2K's folder (`~/.local/share/OpenD2K/Dune 2000`) first prints
what it will create or change, with a diff for `settings.ini` and the exact `d2k` command. It then asks for
confirmation. Without a terminal it needs `--yes`.

**Where `d2k` is found:**
1. `opend2k config --binary PATH`
2. `$OPEND2K_BIN`
3. `$APPDIR/opend2k/d2k`
4. `opend2k/d2k` next to the launcher
5. `$PATH`

**Files and logs:**
- The launcher's own settings: `~/.config/westwood-launcher/opend2k.ini`
- Logs: `~/.local/state/westwood-launcher/`
- When the game exits with an error, the launcher prints the last 50 lines.

## Build and test

```sh
cargo build --release
cargo test
```
