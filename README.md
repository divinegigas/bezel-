# Bezel Builder

Per-game bezels for **RetroArch** and **standalone DuckStation** on Linux (Fedora, Bazzite, SteamOS).
Works with **EmuDeck** and **RetroDECK** installs (including ROMs on external drives) as well as standalone
emulators: the emulators are located by working back from your ROM folder.
It scans your ROM library, matches every game to a [Bezel Project](https://github.com/thebezelproject)
bezel, and writes each emulator's own per-game config. It doesn't depend on any frontend: no EmuDeck
or ES-DE files are modified, so it keeps working whichever frontend launches the game.

- **RetroArch**: per-game overrides in `config/<core>/<rom>.cfg`, written for every installed core that runs the system.
- **GameCube / Wii**: through RetroArch's Dolphin core. Standalone Dolphin has no way to show bezels. Wii games are
  switched to 4:3 per game so they fit the bezel art (optional).
- **DuckStation**: the native `[BorderOverlay]` in `gamesettings/<SERIAL>.ini`. PS1 serials are read from the disc
  (cue/bin, iso, chd, pbp, m3u) and mapped to exact Redump names via DuckStation's game database.
- **Safe**: everything is written inside your home folder, pre-existing configs are backed up, and every change is
  recorded in a manifest. `bezel-builder undo` reverts all of it. ROM files are only ever read.

See [docs/RESEARCH.md](docs/RESEARCH.md) for how each part was verified against the emulators' source code.

> Also in this repo: [RA2 Launcher](ra2-launcher/), a one-window launcher for Red Alert 2: Yuri's Revenge on the
> VERA20K engine, with the same look.

## Usage

```sh
bezel-builder detect             # what was found (ROM root, RetroArch, DuckStation, cores)
bezel-builder match              # which bezel each game gets, colour-coded by confidence
bezel-builder match --low-only   # only the doubtful ones
bezel-builder apply --dry-run    # every file that would be written; writes nothing
bezel-builder apply              # do it
bezel-builder undo               # put everything back
bezel-builder gui                # the desktop app (or just launch the AppImage)
```

Options: `--roms PATH`, `--system psx snes`, `--style theme|sa`, `--fit adaptive|exact`,
`--resolution 1080p|1440p|4k|WxH` (exact fit only), `--offline`.

### Fit modes (RetroArch)

- **Adaptive** (default) is resolution-independent. The game is drawn full-height at the bezel's screen aspect,
  and the overlay is scaled so its transparent "screen" lands exactly on the game. It works at any 16:9
  resolution, including Gamescope game mode, but crops a few percent off the bezel's outer edge.
- **Exact** is a pixel-perfect custom viewport for one output resolution.

When the screen isn't 16:9 (16:10 Steam Deck, ultrawide) and the resolution is known (set in Settings, or
auto-detected by the GUI), adaptive mode also counter-stretches the overlay. The bezel then keeps its true
proportions and its screen opening still lines up with the game.

DuckStation's border overlay is resolution-independent by design, so it needs no setting.

## Installing and updating

Download `Bezel_Builder-x86_64.AppImage` from the [latest release](https://github.com/divinegigas/bezel-/releases/latest),
make it executable (`chmod +x`, or open it with Gear Lever on Bazzite) and run it.

The app updates itself. On startup it checks for a new release and shows a banner. *Update now* downloads the
new AppImage, verifies its SHA-256 and swaps it in place, then restarts. Your settings, applied bezels and
undo history live in your home folder and are kept. You can also use More → Check for updates, or
`./Bezel_Builder-x86_64.AppImage self-update` from a terminal. The startup check can be turned off in
Settings → Display. Gear Lever and AppImageUpdate can update it too, via the embedded update information.

**Publishing a release** (maintainers): bump `__version__` in `bezel_builder/__init__.py` and `pyproject.toml`,
add a `CHANGELOG.md` section, then either push a tag `vX.Y.Z` or run the *Release* workflow from the Actions tab. It runs the
tests, builds the AppImage and publishes it.

## Data locations

| What | Where |
|---|---|
| Settings | `~/.config/bezel-builder/settings.json` |
| Download cache, manifest, backups | `~/.local/share/bezel-builder/` |
| Installed bezel images | `<retroarch>/overlays/bezel-builder/` (readable by the Flatpak) |

## Development

```sh
pip install -e '.[gui,dev]'
pytest                                   # uses the fake ROM tree in tests/fixtures/
python3 tests/fixtures/make_fixtures.py  # regenerate fixtures (needs chdman for the .chd)
python3 tools/build_index.py             # rebuild bundled Bezel Project indexes
./build-appimage.sh                      # build the AppImage
```

CHD serial reading uses [libchdr](https://github.com/rtissera/libchdr) (BSD-3), bundled in the AppImage.
Set `BEZEL_BUILDER_LIBCHDR=/path/to/libchdr.so` when running from source.

Bezel artwork is by The Bezel Project and is downloaded from their repositories on demand; it isn't
redistributed here.
