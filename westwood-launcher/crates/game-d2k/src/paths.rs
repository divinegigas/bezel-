//! Where OpenD2K and the launcher keep things on Linux.
//!
//! OpenD2K's user folder is SDL's pref path for ("OpenD2K", "Dune 2000"):
//! `$XDG_DATA_HOME/OpenD2K/Dune 2000/` (else `~/.local/share/...`). It holds `settings.ini`,
//! `opend2k.log`, saves, `artpacks/`, `GameData/` (unpacked installers and CDs) and `Movies/`
//! (cutscene installers). `--user-dir DIR` moves all of it to DIR; the launcher passes that
//! through when configured.

use std::path::{Path, PathBuf};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Layout {
    /// OpenD2K's user folder.
    pub user_dir: PathBuf,
    /// Whether `user_dir` is an override (passed as `--user-dir`).
    pub overridden: bool,
}

impl Layout {
    pub fn default_user_dir() -> PathBuf {
        wl_core::xdg::data_home().join("OpenD2K").join("Dune 2000")
    }

    pub fn new(user_dir_override: Option<&Path>) -> Self {
        match user_dir_override {
            Some(p) => Self {
                user_dir: p.to_path_buf(),
                overridden: true,
            },
            None => Self {
                user_dir: Self::default_user_dir(),
                overridden: false,
            },
        }
    }

    pub fn settings_ini(&self) -> PathBuf {
        self.user_dir.join("settings.ini")
    }
    pub fn game_log(&self) -> PathBuf {
        self.user_dir.join("opend2k.log")
    }
    /// Where installers and CDs are unpacked (`<GameData>/<name>/Dune 2000/data`).
    pub fn game_data(&self) -> PathBuf {
        self.user_dir.join("GameData")
    }
    /// Where cutscene installers put their VQA files.
    pub fn movies(&self) -> PathBuf {
        self.user_dir.join("Movies")
    }
    pub fn artpacks(&self) -> PathBuf {
        self.user_dir.join("artpacks")
    }
}

/// The launcher's own files (outside OpenD2K's folder).
pub fn launcher_config_file() -> PathBuf {
    wl_core::xdg::config_home()
        .join("westwood-launcher")
        .join("opend2k.ini")
}

pub fn launcher_log_dir() -> PathBuf {
    wl_core::xdg::state_home().join("westwood-launcher")
}
