# westwood-launcher

A personal, offline launcher for open-source rebuilds of Westwood games, on Fedora. It's one Rust
workspace with a shared core and one profile per game. The first profile is **OpenD2K** (Dune 2000). The RA2 / VERA20K
profile comes later.

No game files are bundled, and nothing is downloaded.

Milestone 1 is done: the shared core and an OpenD2K command-line front end. Milestone 2 is the GUI.
[docs/opend2k-findings.md](docs/opend2k-findings.md) lists what was verified in OpenD2K's source.

```
crates/core/      round-trip INI editing, change plans (shown before anything is written),
                  copying with progress, process launch with log capture, XDG paths
crates/game-d2k/  OpenD2K profile: source detection (PC CD / PS1 / installer / folder),
                  import, settings.ini, art packs, Vulkan check, launch arguments
crates/cli/       `westwood-launcher opend2k ...` (milestone 1)
```

## Usage

```sh
westwood-launcher opend2k identify ~/Games/Dune2000.cue   # PC CD? PlayStation? installer? folder?
westwood-launcher opend2k import   ~/Games/Dune2000.cue   # shows the plan, asks before doing it
westwood-launcher opend2k import   "Dune 2000 Gruntmods Edition 1.6.7.exe"
westwood-launcher opend2k import   Dune_2000_English_Cutscene_Installer_1.1_Silent.exe
westwood-launcher opend2k import   ~/old/Dune\ 2000 [--in-place]  # copied into GameData by default
westwood-launcher opend2k import   ps1-dune2000.cue       # PlayStation cutscenes, passed as --ps1
westwood-launcher opend2k artpack import OpenD2K-art-pack-0.0.4.zip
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
