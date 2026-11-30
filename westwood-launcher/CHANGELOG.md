# OpenD2K Launcher changelog

Releases are tagged `opend2k-launcher-v<version>` in this repository. The launcher's
"Check for updates" button reads the newest one.

## 0.2.0

- **Check for updates** button: finds a newer launcher on GitHub, downloads it, checks its SHA-256, replaces the AppImage and restarts. It only goes online when you press it.
- **Download the 3D art** button: fetches OpenD2K's art packs (about 1 GB) with a progress bar, checks them against the release's checksums, keeps the zips as an offline backup and installs them.
- New look: Dune colours, the Play font OpenD2K uses, the OpenD2K icon, section cards and wizard step markers.
- Clearer disc-image choice: pick the `.cue` (or the `.bin` / `.iso` if there is no `.cue`).

## 0.1.0

- First version: wizard (game data, cutscenes, art packs, graphics preset), import from the PC CD (`.cue`/`.bin`/`.iso`, mounted or copied), installed folders and the Gruntmods installer, offline settings, Play with logs.
