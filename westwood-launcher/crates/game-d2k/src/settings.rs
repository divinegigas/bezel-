//! OpenD2K's `settings.ini` (flat `key=value` lines) and the graphics presets.
//!
//! Verified against OpenD2K 0.0.4 (src/platform/settings.cpp):
//! - `artPackUpdateCheck=0` turns off BOTH automatic checks (the app update check and the art
//!   pack check), which only ever run when Options opens.
//! - `firstRunArtPackAsked=1` skips the one-time welcome page that offers the art pack download.
//! - `graphicsPreset` in the file is *derived* from ~20 other keys when the game saves; writing it
//!   alone does not switch presets. The launcher passes `--graphics-preset NAME` instead, which
//!   applies the preset's values (and the game then saves them).
//! - The game rewrites the whole file from its own struct on every exit, so keys it does not
//!   know are dropped by the game itself; values it knows are kept.
//! - Every run of `d2k` (even `--install-only`) saves `settings.ini` and writes `opend2k.log`.

use std::fmt;
use std::path::Path;
use std::str::FromStr;
use wl_core::{Ini, Plan};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Preset {
    Original,
    Enhanced,
    ThreeD,
}

impl Preset {
    pub const ALL: [Preset; 3] = [Preset::Original, Preset::Enhanced, Preset::ThreeD];

    /// The value of `--graphics-preset`.
    pub fn arg(self) -> &'static str {
        match self {
            Preset::Original => "original",
            Preset::Enhanced => "enhanced",
            Preset::ThreeD => "3d",
        }
    }

    pub fn label(self) -> &'static str {
        match self {
            Preset::Original => "Original (1998 look and rules)",
            Preset::Enhanced => "Enhanced (2D)",
            Preset::ThreeD => "3D (needs the 3D art pack and Vulkan)",
        }
    }
}

impl fmt::Display for Preset {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.arg())
    }
}

impl FromStr for Preset {
    type Err = String;
    fn from_str(s: &str) -> Result<Self, String> {
        match s.to_ascii_lowercase().as_str() {
            "original" => Ok(Preset::Original),
            "enhanced" => Ok(Preset::Enhanced),
            "3d" => Ok(Preset::ThreeD),
            _ => Err(format!("unknown preset '{s}' (original, enhanced or 3d)")),
        }
    }
}

/// The keys the launcher keeps set for offline play.
pub const OFFLINE_KEYS: [(&str, &str); 2] =
    [("artPackUpdateCheck", "0"), ("firstRunArtPackAsked", "1")];

/// Whether the file already has the offline values.
pub fn is_offline(settings_ini: &Path) -> bool {
    match Ini::load(settings_ini) {
        Ok(ini) => OFFLINE_KEYS.iter().all(|(k, v)| ini.get("", k) == Some(v)),
        Err(_) => false,
    }
}

/// The edit that turns the update checks off (adds the keys to a new file when there is none,
/// so the first run of the game already starts offline).
pub fn offline_plan(settings_ini: &Path) -> std::io::Result<Plan> {
    let before = match std::fs::read(settings_ini) {
        Ok(b) => Some(String::from_utf8_lossy(&b).to_string()),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => None,
        Err(e) => return Err(e),
    };
    let mut ini = Ini::parse(before.as_deref().unwrap_or(""));
    for (k, v) in OFFLINE_KEYS {
        ini.set("", k, v);
    }
    let mut plan = Plan::new(format!(
        "Turn off OpenD2K's update checks in {}",
        settings_ini.display()
    ));
    plan.edit(settings_ini, before, ini.render());
    Ok(plan)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn offline_edit() {
        let d = tempfile::tempdir().unwrap();
        let f = d.path().join("settings.ini");
        let p = offline_plan(&f).unwrap();
        assert!(!p.is_empty());
        p.apply_edits().unwrap();
        assert_eq!(
            std::fs::read_to_string(&f).unwrap(),
            "artPackUpdateCheck=0\nfirstRunArtPackAsked=1\n"
        );
        assert!(is_offline(&f));
        assert!(offline_plan(&f).unwrap().is_empty());

        std::fs::write(&f, "dataDir=/d\ngraphics=enhanced\nartPackUpdateCheck=1\nfirstRunArtPackAsked=0\nvolume=5\n").unwrap();
        assert!(!is_offline(&f));
        let p = offline_plan(&f).unwrap();
        let r = p.render();
        assert!(
            r.contains("- artPackUpdateCheck=1") && r.contains("+ artPackUpdateCheck=0"),
            "{r}"
        );
        p.apply_edits().unwrap();
        assert_eq!(
            std::fs::read_to_string(&f).unwrap(),
            "dataDir=/d\ngraphics=enhanced\nartPackUpdateCheck=0\nfirstRunArtPackAsked=1\nvolume=5\n"
        );
    }

    #[test]
    fn presets() {
        assert_eq!("3D".parse::<Preset>().unwrap(), Preset::ThreeD);
        assert!("custom".parse::<Preset>().is_err());
        assert_eq!(Preset::Enhanced.to_string(), "enhanced");
    }
}
