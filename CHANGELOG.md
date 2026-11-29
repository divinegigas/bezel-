# Changelog

## 0.3.1

- **Turn bezels off for a whole system.** Select it in the sidebar and click *Turn off bezels for …* above the grid
  (or right-click the system). Its games stay listed as "Turned off"; the next Apply removes any bezels already
  installed for them, and other systems are untouched. Same button to turn them back on. A bezel you pick for one
  game still applies even when its system is off.
- **Bulk "No bezel".** Ctrl-click / Shift-click (Ctrl+A for everything in view) to select several games; the side
  panel offers *No bezel for these* and *Reset to automatic match*. Also on the grid's right-click menu.
- Games you switched off no longer count as "worth a look" or show under *Needs review only*.
- *Apply* stays available when there are installed bezels to remove.

## 0.3.0

- **GameCube and Wii bezels** through RetroArch's Dolphin core. Overrides are written for both names the core
  goes by (`dolphin-emu`, `Dolphin`) plus Ishiiruka. Standalone Dolphin can't display bezels; GC/Wii games show
  a note explaining how to switch to the RetroArch core in RetroDECK / ES-DE.
- **Wii games fit the frame:** the Dolphin core runs Wii games in widescreen by default, which would squeeze them
  into the 4:3 bezel. Games that get a bezel are switched to 4:3 (your other Dolphin settings are kept).
  Optional: Settings → Matching.
- More GC/Wii file types recognised (.wia, .tgc, .wad, .dol, .elf, .m3u).

## 0.2.5

- **RetroDECK support.** RetroArch and DuckStation are found by working back from your ROM folder: Bezel Builder
  reads RetroDECK's own settings (`retrodeck.json`) to tie the ROM folder (also on external drives) to the
  RetroDECK install, and uses the RetroArch and DuckStation bundled inside it, including its cores.
- RetroDECK's ROM folder is detected automatically.
- The sidebar shows "RetroDECK" as the source.

## 0.2.4

- **Finds RetroArch and DuckStation much more reliably.** Besides the standard locations, it follows EmuDeck's
  links in `Emulation/saves` back to each emulator's folder, searches your home folder for their settings,
  and accepts emulators that are installed but haven't saved settings yet.
- **Settings → Paths → Find** searches for each emulator and lets you pick if there's more than one.
- If neither emulator is found you get a clear message with a *Find them…* button; the sidebar card opens Paths.
- Warns when the app was started inside another app's sandbox (e.g. Gear Lever's Launch button), where it
  can't see RetroArch's settings, and stores its own settings in the right place even then.

## 0.2.3

- **Fix: Apply silently did nothing** when no file could be written (it showed a small "Already up to date"
  message and reset). It now explains exactly why, e.g. "72 games: no installed RetroArch core", with
  what to do about it, and writes a full report to `~/.local/share/bezel-builder/last-apply.log`.
- RetroArch cores are found where RetroArch is configured to load them (`libretro_directory` in
  retroarch.cfg) and in the Flatpak's own core folder. If none can be found, overrides are written for every
  core that supports the system instead of skipping everything.

## 0.2.2

- Downloads (bezels, updates, game database) now trust your system's certificate store as well as the
  AppImage's built-in one, so they also work behind proxies or with custom/corporate certificates.

## 0.2.1

- After an update, the first launch confirms it ("Updated to 0.2.1") with a link to what's new.
- `bezel-builder self-update [--check]` for updating from a terminal (e.g. over SSH or from game mode).
- Toasts can carry an action link.

## 0.2.0

- **Updates from inside the app.** Bezel Builder checks for a new version on startup and shows a banner;
  *Update now* downloads it, verifies its checksum and restarts into it. Your settings, applied bezels and
  undo history are kept. Manual check: More → Check for updates. Can be turned off in Settings → Display.
- Gear Lever / AppImageUpdate can also update the AppImage (embedded update information).
- Redesigned GUI: framing preview first, picture grid of alternatives with preview-before-use,
  live status counts, emulator status, applied badges, toasts and clear empty states.

## 0.1.0

- First version: scanner, PS1 disc serials, Bezel Project matching, RetroArch per-game overrides,
  DuckStation per-game border overlays, manifest with backups and full undo, CLI and GUI, AppImage.
