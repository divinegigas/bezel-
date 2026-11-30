//! Starting the game.

use crate::artpack;
use crate::config::Config;
use crate::paths::Layout;
use crate::settings::Preset;
use crate::system::{self, Vulkan};
use std::path::Path;

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Problem {
    /// The 3D preset is chosen but no 3D art pack is installed (the game would not offer it).
    No3dPack,
    /// 3D is chosen and Vulkan looks unavailable.
    NoVulkan(String),
    /// The configured data folder is gone (an unplugged drive?).
    DataMissing(String),
}

impl Problem {
    pub fn message(&self) -> String {
        match self {
            Problem::No3dPack => "the 3D preset needs the OpenD2K 3D art pack (artpacks/<name>/ with pack.ini, models/ and DATA/); \
                                  import it with `artpack import`"
                .into(),
            Problem::NoVulkan(why) => format!("3D mode renders with Vulkan, and {why}"),
            Problem::DataMissing(d) => format!("the data folder {d} is missing; import again or plug the drive in"),
        }
    }
    /// Whether launching should stop (the rest are warnings).
    pub fn blocking(&self) -> bool {
        matches!(self, Problem::No3dPack | Problem::DataMissing(_))
    }
}

pub fn check(cfg: &Config, layout: &Layout) -> Vec<Problem> {
    let mut p = Vec::new();
    if let Some(d) = &cfg.data_dir {
        if crate::source::normalize_data_dir(d).is_none() {
            p.push(Problem::DataMissing(d.display().to_string()));
        }
    }
    if cfg.preset == Some(Preset::ThreeD) {
        if !artpack::has_3d_pack(&layout.artpacks()) {
            p.push(Problem::No3dPack);
        }
        if let Vulkan::Missing(why) = system::vulkan() {
            p.push(Problem::NoVulkan(why));
        }
    }
    p
}

/// The game's arguments for a normal start.
pub fn args(cfg: &Config, layout: &Layout, extra: &[String]) -> Vec<String> {
    let mut a = Vec::new();
    let mut push = |k: &str, v: &Path| {
        a.push(k.to_string());
        a.push(v.to_string_lossy().to_string());
    };
    if layout.overridden {
        push("--user-dir", &layout.user_dir);
    }
    if let Some(d) = &cfg.data_dir {
        push("--data", d);
    }
    if let Some(img) = &cfg.ps1_image {
        push("--ps1", img);
    }
    if let Some(preset) = cfg.preset {
        a.push("--graphics-preset".into());
        a.push(preset.arg().into());
    }
    a.extend(extra.iter().cloned());
    a
}

/// Where the cutscenes come from, if anywhere: the game folder's `movies/` (the CD import puts the
/// disc's VQAs there; Gruntmods ships 0-byte placeholders), `<user dir>/Movies` (cutscene
/// installers) or a PlayStation image.
pub fn cutscene_source(cfg: &Config, layout: &Layout) -> Option<String> {
    let real_vqas = |dir: &Path| {
        std::fs::read_dir(dir)
            .into_iter()
            .flatten()
            .flatten()
            .filter(|e| {
                e.path()
                    .extension()
                    .is_some_and(|x| x.eq_ignore_ascii_case("vqa"))
                    && e.metadata().map(|m| m.len() > 0).unwrap_or(false)
            })
            .count()
    };
    if let Some(game) = cfg.data_dir.as_deref().and_then(Path::parent) {
        if let Some(movies) = wl_core::fsops::find_child_nocase(game, "movies") {
            let n = real_vqas(&movies);
            if n > 0 {
                return Some(format!("{n} movies in the game folder"));
            }
        }
    }
    let n = real_vqas(&layout.movies());
    if n > 0 {
        return Some(format!("{n} movies from a cutscene installer"));
    }
    cfg.ps1_image
        .as_ref()
        .map(|p| format!("PlayStation disc {}", p.display()))
}

/// `LD_LIBRARY_PATH` without Steam's runtime folders. Steam puts its own (older) libraries
/// there for every non-Steam game; OpenD2K is built for the system's.
pub fn clean_library_path(v: &str) -> String {
    v.split(':')
        .filter(|p| {
            !p.is_empty()
                && !p.contains("steam-runtime")
                && !p.contains("/ubuntu12_")
                && !p.contains("/steamrt")
        })
        .collect::<Vec<_>>()
        .join(":")
}

/// The command that starts the game.
pub fn command(d2k: &Path, args: &[String]) -> std::process::Command {
    let mut c = std::process::Command::new(d2k);
    c.args(args);
    if let Ok(v) = std::env::var("LD_LIBRARY_PATH") {
        let clean = clean_library_path(&v);
        if clean.is_empty() {
            c.env_remove("LD_LIBRARY_PATH");
        } else if clean != v {
            c.env("LD_LIBRARY_PATH", clean);
        }
    }
    c
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn strips_steam_runtime() {
        assert_eq!(
            clean_library_path("/home/u/.steam/ubuntu12_32/steam-runtime/lib:/usr/lib64::/home/u/.local/share/Steam/ubuntu12_64"),
            "/usr/lib64"
        );
    }

    #[test]
    fn builds_args_and_checks() {
        let d = tempfile::tempdir().unwrap();
        let layout = Layout::new(None);
        let cfg = Config {
            data_dir: Some(d.path().join("data")),
            preset: Some(Preset::Original),
            ps1_image: Some("/d/ps1.cue".into()),
            ..Config::default()
        };
        let a = args(&cfg, &layout, &["--mute".into()]);
        assert_eq!(a[0], "--data");
        assert!(a.windows(2).any(|w| w == ["--graphics-preset", "original"]));
        assert!(a.windows(2).any(|w| w == ["--ps1", "/d/ps1.cue"]));
        assert_eq!(a.last().unwrap(), "--mute");
        assert!(!a.contains(&"--user-dir".to_string()));
        assert_eq!(
            check(&cfg, &layout),
            vec![Problem::DataMissing(
                d.path().join("data").display().to_string()
            )]
        );

        let user = Layout::new(Some(d.path()));
        let three = Config {
            preset: Some(Preset::ThreeD),
            ..Config::default()
        };
        assert!(check(&three, &user).contains(&Problem::No3dPack));
        assert_eq!(args(&three, &user, &[])[0], "--user-dir");
    }
}
