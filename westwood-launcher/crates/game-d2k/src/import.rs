//! Importing game data: a plan first (shown to the user), then the work.
//!
//! - PC CD (image / mounted / copied) and installers: `d2k --install-from[-cd] SRC --install-only
//!   --game-data-root <user dir>/GameData`. Headless (no window), exit code 0/1, progress lines
//!   on stderr. Passing `--game-data-root` (the same folder OpenD2K would use anyway) keeps the
//!   game from storing `dataDir` in settings.ini; the launcher passes `--data` itself.
//! - An installed folder: copied into GameData (default) or used in place.
//! - A PlayStation image: remembered for `--ps1` at launch.

use crate::config::{Config, FolderMode};
use crate::paths::Layout;
use crate::settings;
use crate::source::{normalize_data_dir, CdForm, Source};
use std::path::{Path, PathBuf};
use std::process::Command;
use wl_core::{Change, Plan};

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Action {
    RunD2k { args: Vec<String>, cutscenes: bool },
    CopyFolder { from: PathBuf, to: PathBuf },
    UseFolder { data_dir: PathBuf },
    SetPs1 { image: PathBuf },
}

#[derive(Debug, Clone)]
pub struct ImportPlan {
    pub plan: Plan,
    pub action: Action,
}

/// The arguments that make `d2k` unpack a source and exit.
pub fn install_args(src: &Path, cd: bool, layout: &Layout) -> Vec<String> {
    let mut a = Vec::new();
    if layout.overridden {
        a.push("--user-dir".into());
        a.push(layout.user_dir.to_string_lossy().into());
    }
    a.push(
        if cd {
            "--install-from-cd"
        } else {
            "--install-from"
        }
        .into(),
    );
    a.push(src.to_string_lossy().into());
    a.push("--install-only".into());
    a.push("--game-data-root".into());
    a.push(layout.game_data().to_string_lossy().into());
    a
}

fn folder_name(p: &Path) -> String {
    let n = p
        .file_name()
        .map(|s| s.to_string_lossy().to_string())
        .unwrap_or_default();
    if n.is_empty() {
        "Dune 2000 folder".into()
    } else {
        n
    }
}

pub fn plan_import(
    source: &Source,
    layout: &Layout,
    cfg: &Config,
    d2k: &Path,
) -> std::io::Result<ImportPlan> {
    let settings_ini = layout.settings_ini();
    // Any run of d2k saves settings.ini: make it offline first, in the same plan.
    let offline = settings::offline_plan(&settings_ini)?;
    let mut plan = Plan::new(format!("Import: {}", source.describe()));
    let d2k_writes = |extra: String| {
        vec![
            extra,
            format!(
                "{} (saved by every d2k run; dataDir is not changed)",
                settings_ini.display()
            ),
            format!(
                "{} (its log; the previous one becomes opend2k.prev.log)",
                layout.game_log().display()
            ),
        ]
    };
    let action = match source {
        Source::PcCd { path, form } => {
            let label = match form {
                CdForm::Image { volume, .. } => volume.clone(),
                CdForm::Folder => folder_name(path),
            };
            plan.changes.extend(offline.changes);
            let args = install_args(path, true, layout);
            let mut argv = vec![d2k.to_string_lossy().to_string()];
            argv.extend(args.iter().cloned());
            plan.push(Change::Run {
                argv,
                writes: d2k_writes(format!(
                    "{}/Dune 2000 CD ({label})/ (SETUP.Z unpacked + MISSIONS, MUSIC, MOVIES copied; about 740 MB)",
                    layout.game_data().display()
                )),
            });
            Action::RunD2k {
                args,
                cutscenes: false,
            }
        }
        Source::Installer { path, cutscenes } => {
            plan.changes.extend(offline.changes);
            let args = install_args(path, false, layout);
            let mut argv = vec![d2k.to_string_lossy().to_string()];
            argv.extend(args.iter().cloned());
            let target = if *cutscenes {
                format!(
                    "{}/ (the VQA movies, about 500 MB)",
                    layout.movies().display()
                )
            } else {
                format!(
                    "{}/<installer name>/Dune 2000/ (about 660 MB)",
                    layout.game_data().display()
                )
            };
            plan.push(Change::Run {
                argv,
                writes: d2k_writes(target),
            });
            Action::RunD2k {
                args,
                cutscenes: *cutscenes,
            }
        }
        Source::GameFolder { data_dir, .. } => {
            // The game folder is the parent of data/ (it may hold movies/ and Missions next to it).
            let game_root = data_dir.parent().unwrap_or(data_dir).to_path_buf();
            match cfg.folder_mode {
                FolderMode::Copy => {
                    let to = layout
                        .game_data()
                        .join(folder_name(&game_root))
                        .join("Dune 2000");
                    let size = wl_core::fsops::tree_size(&game_root)?;
                    plan.push(Change::CreateTree {
                        path: to.clone(),
                        what: format!("a copy of {} ({} files)", game_root.display(), size.files),
                        bytes: Some(size.bytes),
                    });
                    Action::CopyFolder {
                        from: game_root,
                        to,
                    }
                }
                FolderMode::Link => {
                    plan.push(Change::Note(format!(
                        "the game will use {} where it is (--data)",
                        data_dir.display()
                    )));
                    Action::UseFolder {
                        data_dir: data_dir.clone(),
                    }
                }
            }
        }
        Source::Ps1Disc { path, .. } => {
            plan.push(Change::Note(format!(
                "nothing is copied: the launcher passes --ps1 {} at launch for the PlayStation cutscenes",
                path.display()
            )));
            plan.push(Change::Note(
                "the game data itself must come from the PC CD or the Gruntmods installer".into(),
            ));
            Action::SetPs1 {
                image: path.clone(),
            }
        }
    };
    plan.push(Change::Note(format!(
        "the launcher remembers the result in {}",
        crate::paths::launcher_config_file().display()
    )));
    Ok(ImportPlan { plan, action })
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct D2kOutcome {
    pub data_dir: Option<PathBuf>,
    pub movies_dir: Option<PathBuf>,
}

/// Progress from a `d2k` install line ("  40%  123/456 files").
pub fn parse_progress(line: &str) -> Option<(u32, u64, u64)> {
    let t = line.trim();
    let (pct, rest) = t.split_once('%')?;
    let pct: u32 = pct.trim().parse().ok()?;
    let files = rest.trim().strip_suffix("files")?.trim();
    let (a, b) = files.split_once('/')?;
    Some((pct, a.trim().parse().ok()?, b.trim().parse().ok()?))
}

/// The result lines of `d2k --install-only` (src/platform/app.cpp runInstallFrom).
pub fn parse_outcome(line: &str, out: &mut D2kOutcome) {
    let t = line.trim();
    if let Some(rest) = t.strip_prefix("Using the existing copy ") {
        out.data_dir = Some(PathBuf::from(rest));
    } else if t.starts_with("Unpacked ") {
        if let Some((_, p)) = t.rsplit_once(" -> ") {
            out.data_dir = Some(PathBuf::from(p));
        }
    } else if t.starts_with("Added ") && t.contains(" cutscene files ") {
        if let Some((_, p)) = t.rsplit_once(" to ") {
            out.movies_dir = Some(PathBuf::from(p));
        }
    }
}

/// Runs `d2k` with install arguments, reporting each line. Returns the unpacked data folder.
pub fn run_install(
    d2k: &Path,
    args: &[String],
    log: Option<&Path>,
    on_line: &mut dyn FnMut(&str),
) -> Result<D2kOutcome, String> {
    let mut cmd = Command::new(d2k);
    cmd.args(args);
    let mut outcome = D2kOutcome::default();
    let r = wl_core::process::run_logged(cmd, log, &mut |l| {
        parse_outcome(l, &mut outcome);
        on_line(l);
    })
    .map_err(|e| e.to_string())?;
    if !r.success() {
        let why = r
            .tail
            .iter()
            .rev()
            .find(|l| l.contains("failed"))
            .cloned()
            .unwrap_or_else(|| r.tail.join("\n"));
        return Err(format!("d2k exited with {}: {why}", r.status));
    }
    // Success is also checked on disk, not only from the output.
    if let Some(d) = &outcome.data_dir {
        if normalize_data_dir(d).is_none() {
            return Err(format!(
                "d2k reported {} but it is not a complete data folder",
                d.display()
            ));
        }
    }
    Ok(outcome)
}

/// What an import reports while it runs.
#[derive(Debug, Clone, PartialEq)]
pub enum Event {
    /// 0.0 ..= 1.0, with a short text ("123/456 files").
    Progress(f32, String),
    /// A line of d2k's output.
    Line(String),
}

/// What an accepted import changed in the launcher's config.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Done {
    pub data_dir: Option<PathBuf>,
    pub ps1_image: Option<PathBuf>,
    pub cutscenes: bool,
    /// One line for the user.
    pub summary: String,
}

impl Done {
    pub fn apply_to(&self, cfg: &mut Config) {
        if let Some(d) = &self.data_dir {
            cfg.data_dir = Some(d.clone());
        }
        if let Some(p) = &self.ps1_image {
            cfg.ps1_image = Some(p.clone());
        }
    }
}

/// Performs an accepted plan: its file edits, then its action. Runs on any thread.
pub fn execute(
    ip: &ImportPlan,
    d2k: &Path,
    log: Option<&Path>,
    ev: &mut dyn FnMut(Event),
) -> Result<Done, String> {
    ip.plan
        .apply_edits()
        .map_err(|e| format!("cannot write settings.ini: {e}"))?;
    match &ip.action {
        Action::RunD2k { args, cutscenes } => {
            let outcome = run_install(d2k, args, log, &mut |l| match parse_progress(l) {
                Some((pct, done, total)) => ev(Event::Progress(
                    pct as f32 / 100.0,
                    format!("{done}/{total} files"),
                )),
                None => ev(Event::Line(l.to_string())),
            })?;
            match outcome.data_dir {
                Some(d) => Ok(Done {
                    summary: format!("Game data ready: {}", d.display()),
                    data_dir: Some(d),
                    ..Done::default()
                }),
                None if *cutscenes || outcome.movies_dir.is_some() => Ok(Done {
                    cutscenes: true,
                    summary: "Cutscenes installed.".into(),
                    ..Done::default()
                }),
                None => Err("d2k finished but reported no data folder".into()),
            }
        }
        Action::CopyFolder { from, to } => {
            if let Some(parent) = to.parent() {
                std::fs::create_dir_all(parent).map_err(|e| e.to_string())?;
            }
            wl_core::fsops::copy_tree(from, to, &mut |p| {
                let f = if p.bytes_total == 0 {
                    1.0
                } else {
                    p.bytes_done as f32 / p.bytes_total as f32
                };
                ev(Event::Progress(
                    f,
                    format!("{}/{} files", p.files_done, p.files_total),
                ));
                true
            })
            .map_err(|e| format!("copy failed: {e}"))?;
            let d = normalize_data_dir(to).ok_or("the copy has no complete data folder")?;
            Ok(Done {
                summary: format!("Game data ready: {}", d.display()),
                data_dir: Some(d),
                ..Done::default()
            })
        }
        Action::UseFolder { data_dir } => Ok(Done {
            summary: format!("Using {}", data_dir.display()),
            data_dir: Some(data_dir.clone()),
            ..Done::default()
        }),
        Action::SetPs1 { image } => Ok(Done {
            summary: format!("PlayStation cutscenes from {}", image.display()),
            ps1_image: Some(image.clone()),
            cutscenes: true,
            ..Done::default()
        }),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_d2k_output() {
        assert_eq!(
            parse_progress("   40%  123/456 files"),
            Some((40, 123, 456))
        );
        assert_eq!(parse_progress("Building the game data from x ..."), None);
        let mut o = D2kOutcome::default();
        parse_outcome("Unpacked 14003 files (662.0 MB) in 6.1 s -> /h/GameData/Dune 2000 CD (DUNE2000)/Dune 2000/data", &mut o);
        assert_eq!(
            o.data_dir.as_deref(),
            Some(Path::new(
                "/h/GameData/Dune 2000 CD (DUNE2000)/Dune 2000/data"
            ))
        );
        parse_outcome("Using the existing copy /x/data", &mut o);
        assert_eq!(o.data_dir.as_deref(), Some(Path::new("/x/data")));
        parse_outcome(
            "Added 43 cutscene files (518.0 MB) in 2.0 s to /h/Movies",
            &mut o,
        );
        assert_eq!(o.movies_dir.as_deref(), Some(Path::new("/h/Movies")));
    }

    #[test]
    fn plans() {
        let d = tempfile::tempdir().unwrap();
        let layout = Layout::new(Some(&d.path().join("user")));
        let cfg = Config::default();
        let src = Source::PcCd {
            path: "/media/DUNE2000".into(),
            form: CdForm::Folder,
        };
        let p = plan_import(&src, &layout, &cfg, Path::new("/app/d2k")).unwrap();
        let r = p.plan.render();
        assert!(r.contains("artPackUpdateCheck=0"), "{r}");
        assert!(
            r.contains("--install-from-cd /media/DUNE2000 --install-only --game-data-root"),
            "{r}"
        );
        assert!(r.contains("--user-dir"), "{r}");
        match p.action {
            Action::RunD2k { args, .. } => assert!(args.contains(&"--install-from-cd".to_string())),
            a => panic!("{a:?}"),
        }

        let game = d.path().join("Dune 2000");
        std::fs::create_dir_all(game.join("data/bin")).unwrap();
        std::fs::write(game.join("data/DATA.R16"), b"x").unwrap();
        std::fs::write(game.join("data/bin/Templates.bin"), b"x").unwrap();
        let src = crate::source::classify(&game).unwrap();
        let p = plan_import(&src, &layout, &cfg, Path::new("d2k")).unwrap();
        assert_eq!(
            p.action,
            Action::CopyFolder {
                from: game.clone(),
                to: layout.game_data().join("Dune 2000/Dune 2000")
            }
        );
        let link = Config {
            folder_mode: FolderMode::Link,
            ..Config::default()
        };
        let p = plan_import(&src, &layout, &link, Path::new("d2k")).unwrap();
        assert_eq!(
            p.action,
            Action::UseFolder {
                data_dir: game.join("data")
            }
        );
    }

    #[test]
    fn executes_copy_and_ps1() {
        let d = tempfile::tempdir().unwrap();
        let layout = Layout::new(Some(&d.path().join("user")));
        let game = d.path().join("src/Dune 2000");
        std::fs::create_dir_all(game.join("data/bin")).unwrap();
        std::fs::write(game.join("data/DATA.R16"), b"x").unwrap();
        std::fs::write(game.join("data/bin/Templates.bin"), b"x").unwrap();
        let src = crate::source::classify(&game).unwrap();
        let ip = plan_import(&src, &layout, &Config::default(), Path::new("d2k")).unwrap();
        let mut events = 0;
        let done = execute(&ip, Path::new("d2k"), None, &mut |_| events += 1).unwrap();
        assert!(events > 0);
        let data = layout.game_data().join("Dune 2000/Dune 2000/data");
        assert_eq!(done.data_dir.as_deref(), Some(data.as_path()));
        let mut cfg = Config::default();
        done.apply_to(&mut cfg);
        assert_eq!(cfg.data_dir, Some(data));

        let ps1 = Source::Ps1Disc {
            path: "/x/ps1.cue".into(),
            boot: "SLUS_009.88".into(),
        };
        let ip = plan_import(&ps1, &layout, &cfg, Path::new("d2k")).unwrap();
        let done = execute(&ip, Path::new("d2k"), None, &mut |_| {}).unwrap();
        assert!(done.cutscenes);
        done.apply_to(&mut cfg);
        assert_eq!(cfg.ps1_image.as_deref(), Some(Path::new("/x/ps1.cue")));
        assert!(cfg.data_dir.is_some(), "a PS1 import keeps the game data");
    }
}
