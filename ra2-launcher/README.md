# RA2 Launcher

A one-window launcher for **Red Alert 2: Yuri's Revenge** on the open-source
[VERA20K](https://github.com/YuriPlanet/vera20k) engine, packaged as a single Fedora-friendly AppImage.
It has the same look as Bezel Builder.

- **Import once:** it finds the Steam copy (app 2229850, including other Steam libraries and the Flatpak) and copies
  it into `~/.local/share/RA2Launcher/game`. After that, Steam doesn't need to be installed or online.
  *Choose folder…* takes a CD install or a Wine prefix instead.
- **Pick and play:** choose *Original* or a mod such as **YuriHD2D**, then press **Play**. If the game fails to start, the
  last 50 lines of its output are shown.
- **Mods:** *Import mod…* (or drag a file onto the window) takes a `.zip`, a `.7z` or an extracted folder. It installs
  the mod exactly the way VERA20K's own *Options → Mods → Add Mod* does, so either way gives the same result.
- **Add to Steam:** one button puts the game in your Steam library with artwork, so you can start it from Big
  Picture or a Steam Deck-style setup straight into the game.
- **HD art:** a checkbox for VERA20K's HD art option, switched on for you when an HD pack is imported.
- **Offline:** the launcher makes no network calls, and no game files are included.

Personal use only.

## Use it

```sh
chmod +x RA2_Launcher-x86_64.AppImage
./RA2_Launcher-x86_64.AppImage            # the window
```

Gear Lever adds it to the app menu. The same file also works as a command line:

```sh
./RA2_Launcher-x86_64.AppImage detect                 # what it found: Steam install, engine, Vulkan, mods
./RA2_Launcher-x86_64.AppImage import                 # copy the game from Steam (or: import --from PATH)
./RA2_Launcher-x86_64.AppImage import-mod ~/Downloads/YuriHD2D.zip --name YuriHD2D
./RA2_Launcher-x86_64.AppImage hd on                  # VERA20K's HD art option
./RA2_Launcher-x86_64.AppImage add-to-steam           # add it to your Steam library (close Steam first)
./RA2_Launcher-x86_64.AppImage play --mod YuriHD2D    # or --no-mod
```

### Yuri HD-2D

Download the **VERA20K mod pack** of *C&C Yuri's Revenge HD-2D* from ModDB, not the standalone build. Press
*Import mod…* and choose the `.zip`; there's no need to extract it. The launcher installs it, selects it, and ticks
**HD art**. In a match, Page Up switches between Classic and HD-2D.

How it's installed (the same as in-game Add Mod → Install Only in VERA20K 0.4.3): the zip is unpacked as-is into
`Mods/<name>` (VERA20K reads the HD images from its `hd_art/` folder). The zip itself isn't kept, and `config.toml` isn't
changed. If a download has an extra wrapper folder, which in-game Add Mod would refuse, the launcher removes the wrapper.
`.7z` files work too. The launcher uses `7z` if it's installed, or its bundled extractor otherwise.

The **HD art** checkbox is VERA20K's Options → HD art setting: `[VERA] HdArt=yes|no` in `VERA.INI`. VERA20K creates
`VERA.INI` on its first start, by importing your RA2 settings. If you tick the box before that, the launcher waits
and applies it right after the game first starts. In that one case, switch HD on in Options for the very first session.

### Add to Steam

Close Steam first (Steam → Exit), because Steam rewrites its shortcut list when it quits. Then press **Add to Steam**,
keep or change the name (default *Red Alert 2 Remaster Project*), pick the artwork, and confirm. Start Steam again and
the game is under *Non-Steam games*.

- **What Steam starts:** this AppImage with `play --or-gui`, i.e. straight into the game with the mod you picked last.
  If the game files aren't imported yet, the launcher window opens instead.
- **Artwork:** "Red Alert 2 artwork from Steam" reuses the images Steam has already downloaded for the game you own
  (`appcache/librarycache/2229850`), cropped to the right sizes. "Launcher artwork" is drawn locally in the
  launcher's style. Nothing is downloaded either way.
- **Where it's written:** `userdata/<your account>/config/shortcuts.vdf` (the previous copy is saved as
  `shortcuts.vdf.bak`) and the images in `userdata/<account>/config/grid/`. Your other non-Steam games are left as
  they are. Pressing the button again updates the same entry, so play time and collections stay.
- **Keep the AppImage where it is**, since the shortcut points at its path. If you move it, press Add to Steam again.
- **Flatpak Steam** can only start it if it's allowed to see the AppImage's folder (Flatseal → Steam → Filesystem).

## Where things live

| What | Where |
|---|---|
| Game files (copied from Steam) | `~/.local/share/RA2Launcher/game`. Change it with ⋯ → *Change where game files are kept…* |
| Launcher settings, launch log | `~/.local/share/RA2Launcher/` |
| VERA20K's config, saves, `Mods/` | `~/.local/share/VERA20k/` |

The launcher changes only one line of VERA20K's `config.toml`: `[paths] ra2_dir`. It saves a copy of the old file as
`config.toml.bak` first. If `ra2_dir` already points at a different working game folder, it asks before changing it.
It passes the mod to the engine for each launch (`--mod`/`--no-mod`), so the `mod =` line the in-game Mods menu writes
is never changed. Both folders follow `$XDG_DATA_HOME` when it's set, the same as VERA20K.

## Build the AppImage

```sh
./build-appimage.sh
```

The script downloads the latest VERA20K Linux AppImage from GitHub and puts it inside. To choose the engine yourself:

| | |
|---|---|
| `vendor/*.AppImage` | Drop a VERA20K AppImage (from vera20k.org) in `vendor/` and it's used instead |
| `VERA_TAG=v0.4.3` | Pin a release |
| `VERA_FROM_SOURCE=1` | Clone and `cargo build` VERA20K (Rust ≥ 1.97, `alsa-lib-devel`) |
| `VERA_BINARY=path` | Use a `vera20k` binary you've already built |

Releases: bump `__version__` in `ra2_launcher/__init__.py` and `pyproject.toml`, add a `CHANGELOG.md` section, then push
a tag `ra2-vX.Y.Z` or run *RA2 Launcher release* from the Actions tab.

Development: `pip install -e '.[gui,dev]' && pytest`. The tests use a fake Steam library and a fake engine.

## What was checked in the VERA20K source (v0.4.3)

These are the answers to the brief's open questions:

- **AppImage contents:** `usr/bin/vera20k` (AppRun is a symlink to it) plus `usr/share/vera20k/{Maps,Terrain,languages}`.
  It bundles no libraries and uses the system's Vulkan, ALSA and window libraries. The launcher keeps that layout in
  `$APPDIR/opt/vera20k`.
- **`XDG_DATA_HOME`:** respected when it's an absolute path (`src/util/config.rs`). Otherwise `~/.local/share/VERA20k`.
- **First-run search / zenity prompt:** skipped when `config.toml` names a folder containing `ra2.mix` and `ra2md.mix`
  (`src/app/app_bundle.rs`). The launcher writes that line before every launch, so the prompt never appears.
- **Network:** release builds check for updates on startup, but only when `APPIMAGE` is set. This mattered: inside this
  AppImage, the engine would have offered to replace the *launcher* with a plain VERA20K release. The launcher removes
  `APPIMAGE` from the engine's environment, so there's no update check and no network traffic on startup. The online
  lobby only connects when you open it in the menu.
- **Which files to copy:** the whole folder, except Steam's `steam_api*.dll`/`steam_appid.txt`. Sizes are checked after copying.
- **`config.toml`:** VERA20K reads it with its own line-based parser, not a full TOML library. The launcher therefore edits
  the one line in place, the same way VERA20K's own `set_paths_key` does, instead of rewriting the file.
- **Steam folder name:** VERA20K itself expects `steamapps/common/Command & Conquer Red Alert II`. The launcher reads it
  from `appmanifest_2229850.acf`, so a different name still works.
- **In-game zip import (Add Mod):** unpacks the zip(s) as-is into a hidden `Mods/.vera20k-import-*` folder, under
  `Mods/.vera20k-import.lock`. It requires game files or one of the folders `ini`, `resources`, `maps`, `mixfiles`,
  `taunts`, `hd_art` at the top level, then renames the folder to `Mods/<zip name>`. It doesn't keep the zip or touch
  config. *Install & Play* also writes `[paths] mod`; the launcher passes `--mod` instead. (A `.zip` placed directly in
  a mod folder also works: VERA20K unpacks it to a temporary folder every launch, which is slow for 1.5 GB.)
- **HD on/off:** `[VERA] HdArt=` in `VERA.INI`, which lives in `config.toml`'s `settings_dir` (by default the data folder).
- **Multiplayer/lobby:** the only startup network call found is the update check, which the launcher turns off. The
  online lobby (`src/app/shell_wol/live_service`) is behind its own menu page. There's no setting to disable it, and
  none is needed if you don't open it.
- **Not checked:** the HD-2D zip's exact layout and readme, because it's a 1.5 GB ModDB download. The importer follows
  the same rules as the game, so anything VERA20K accepts, the launcher accepts too.
