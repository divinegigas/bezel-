# RA2 Launcher

A one-window launcher for **Red Alert 2: Yuri's Revenge** on the open-source
[VERA20K](https://github.com/YuriPlanet/vera20k) engine, packaged as a single Fedora-friendly AppImage.
It has the same look as Bezel Builder.

- **Import once:** it finds the Steam copy (app 2229850, including other Steam libraries and the Flatpak) and copies
  it into `~/.local/share/RA2Launcher/game`. After that, Steam doesn't need to be installed or online.
  *Choose folder…* takes a CD install or a Wine prefix instead.
- **Pick and play:** choose *Original* or a mod such as **YuriHD2D**, then press **Play**. If the game fails to start, the
  last 50 lines of its output are shown.
- **Mods:** *Import mod…* (or drag a file onto the window) takes a `.zip`, a `.7z` or an extracted folder. It strips the
  wrapper folders downloads usually have and installs the files into VERA20K's `Mods/<Name>/`.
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
./RA2_Launcher-x86_64.AppImage import-mod ~/Downloads/YuriHD2D.7z --name YuriHD2D
./RA2_Launcher-x86_64.AppImage play --mod YuriHD2D    # or --no-mod
```

### Yuri HD-2D

Download the **VERA20K mod pack** of *C&C Yuri's Revenge HD-2D* from ModDB, not the standalone build. Press
*Import mod…*, choose the download, and keep the suggested name `YuriHD2D`. Then pick it in the dropdown. In a
match, Page Up switches between Classic and HD-2D art.

`.7z` files are opened with the bundled extractor, or with `7z` if p7zip is installed, which is faster for the 1.5 GB pack.
If the launcher warns that the mod has subfolders, check the pack's readme: VERA20K only reads files that sit directly
in `Mods/<Name>/`.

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
- **Not checked:** the HD-2D pack's exact archive layout, because it's a 1.5 GB ModDB download. The importer handles
  wrapper folders, a `mod.ini` anywhere inside, and warns about subfolders. Tell me what the readme says if anything looks off.
