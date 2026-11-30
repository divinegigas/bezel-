//! The launcher's own settings for OpenD2K (`~/.config/westwood-launcher/opend2k.ini`), kept
//! with the same round-trip INI editor so hand edits survive.

use crate::settings::Preset;
use std::io;
use std::path::{Path, PathBuf};
use wl_core::Ini;

const SECTION: &str = "opend2k";

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum FolderMode {
    /// Copy an installed game folder into OpenD2K's GameData (the default: no dependency on an
    /// external drive).
    #[default]
    Copy,
    /// Use the folder where it is (`--data DIR`).
    Link,
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Config {
    /// The d2k binary (empty: searched, see system::binary_candidates).
    pub binary: Option<PathBuf>,
    /// OpenD2K's user folder override (`--user-dir`); None = `~/.local/share/OpenD2K/Dune 2000`.
    pub user_dir: Option<PathBuf>,
    /// The `.../data` folder passed as `--data`.
    pub data_dir: Option<PathBuf>,
    /// Passed as `--graphics-preset`; None = leave the game's own choice alone.
    pub preset: Option<Preset>,
    /// A PlayStation disc image for its cutscenes (`--ps1`).
    pub ps1_image: Option<PathBuf>,
    pub folder_mode: FolderMode,
    /// The offline archive folder (None: looked for next to the AppImage, see archive::candidates).
    pub archive_dir: Option<PathBuf>,
    /// The first-run wizard was finished or skipped.
    pub setup_done: bool,
}

fn path_of(ini: &Ini, key: &str) -> Option<PathBuf> {
    ini.get(SECTION, key)
        .map(str::trim)
        .filter(|v| !v.is_empty())
        .map(PathBuf::from)
}

impl Config {
    pub fn load(file: &Path) -> io::Result<(Self, Ini)> {
        let ini = Ini::load(file)?;
        let cfg = Config {
            binary: path_of(&ini, "binary"),
            user_dir: path_of(&ini, "user_dir"),
            data_dir: path_of(&ini, "data_dir"),
            preset: ini
                .get(SECTION, "preset")
                .and_then(|v| v.trim().parse().ok()),
            ps1_image: path_of(&ini, "ps1_image"),
            folder_mode: match ini.get(SECTION, "folder_mode").map(str::trim) {
                Some("link") => FolderMode::Link,
                _ => FolderMode::Copy,
            },
            archive_dir: path_of(&ini, "archive_dir"),
            setup_done: ini.get(SECTION, "setup_done").map(str::trim) == Some("1"),
        };
        Ok((cfg, ini))
    }

    /// Writes the values into `ini` (keeping everything else) and saves it.
    pub fn save(&self, file: &Path, mut ini: Ini) -> io::Result<()> {
        let p = |o: &Option<PathBuf>| {
            o.as_ref()
                .map(|p| p.to_string_lossy().to_string())
                .unwrap_or_default()
        };
        ini.set(SECTION, "binary", &p(&self.binary));
        ini.set(SECTION, "user_dir", &p(&self.user_dir));
        ini.set(SECTION, "data_dir", &p(&self.data_dir));
        ini.set(
            SECTION,
            "preset",
            self.preset.map(Preset::arg).unwrap_or(""),
        );
        ini.set(SECTION, "ps1_image", &p(&self.ps1_image));
        ini.set(
            SECTION,
            "folder_mode",
            if self.folder_mode == FolderMode::Link {
                "link"
            } else {
                "copy"
            },
        );
        ini.set(
            SECTION,
            "setup_done",
            if self.setup_done { "1" } else { "0" },
        );
        wl_core::plan::write_atomic(file, ini.render().as_bytes(), false)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn round_trip() {
        let d = tempfile::tempdir().unwrap();
        let f = d.path().join("c/opend2k.ini");
        let (c, ini) = Config::load(&f).unwrap();
        assert_eq!(c, Config::default());
        let c2 = Config {
            data_dir: Some("/g/data".into()),
            preset: Some(Preset::ThreeD),
            folder_mode: FolderMode::Link,
            setup_done: true,
            ..c
        };
        let mut ini = ini;
        ini.set("other", "keep", "me");
        c2.save(&f, ini).unwrap();
        let (c3, ini3) = Config::load(&f).unwrap();
        assert_eq!(c3, c2);
        assert_eq!(ini3.get("other", "keep"), Some("me"));
    }
}
