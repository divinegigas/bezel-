# Changelog

## 0.2.0

- **Add to Steam:** puts the game in your Steam library as a non-Steam game, with capsule, banner, hero, logo and icon
  artwork. It uses Steam's own cached Red Alert 2 art when it's on your PC, or the launcher's own design. Playing it from
  Steam starts the game straight away with the mod you picked last (or opens the launcher if setup isn't done yet).
  Pressing it again updates the same entry instead of adding a second one.
- Mods are installed the same way as VERA20K's in-game Add Mod; HD art checkbox (`[VERA] HdArt` in VERA.INI).

## 0.1.0

- First version: one window to import the game from Steam (or any folder), pick a mod and press Play.
- Bundles the VERA20K engine; makes no network calls.
- Mod import from .zip, .7z or a folder, with wrapper folders stripped (built for the Yuri HD-2D art pack).
- Shows the last 50 lines of output if the game fails to start.
