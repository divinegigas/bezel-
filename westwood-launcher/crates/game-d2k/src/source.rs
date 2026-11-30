//! What a chosen path is, and so how it is imported.
//!
//! OpenD2K (0.0.4) imports the 1998 PC CD itself, as an image (.iso, raw .bin or its .cue), a
//! mounted CD or a copied CD folder: it unpacks `SETUP/SETUP.Z` (InstallShield 3, not a CAB, so
//! not something `unshield` reads) and copies the disc's MISSIONS, MUSIC and MOVIES folders.
//! A PlayStation disc is not game data; OpenD2K can take its cutscenes (and Russian speech)
//! with `--ps1 IMAGE`.

use crate::disc::Image;
use std::fs::File;
use std::io::{self, Read};
use std::path::{Path, PathBuf};
use wl_core::fsops::{find_child_nocase, find_path_nocase};

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum CdForm {
    Image { volume: String, raw: bool },
    Folder,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Source {
    /// The Dune 2000 PC CD: imported by `d2k --install-from-cd PATH`.
    PcCd { path: PathBuf, form: CdForm },
    /// A PlayStation disc image: cutscenes only (`--ps1 IMAGE`).
    Ps1Disc { path: PathBuf, boot: String },
    /// An NSIS installer: the Gruntmods Edition (game data) or a Gruntmods cutscene installer
    /// (movies only). Both go through `d2k --install-from EXE`; OpenD2K tells them apart.
    Installer { path: PathBuf, cutscenes: bool },
    /// An installed game: `data_dir` is the `.../data` folder OpenD2K wants.
    GameFolder { path: PathBuf, data_dir: PathBuf },
}

impl Source {
    pub fn describe(&self) -> String {
        match self {
            Source::PcCd {
                form: CdForm::Image { volume, raw },
                ..
            } => {
                format!(
                    "Dune 2000 PC CD image (volume {volume}, {})",
                    if *raw { "raw BIN" } else { "ISO" }
                )
            }
            Source::PcCd {
                form: CdForm::Folder,
                ..
            } => "Dune 2000 PC CD (mounted disc or copied CD folder)".into(),
            Source::Ps1Disc { boot, .. } => {
                format!("PlayStation disc ({boot}): cutscenes only, not game data")
            }
            Source::Installer {
                cutscenes: true, ..
            } => "Gruntmods cutscene installer (movies only)".into(),
            Source::Installer {
                cutscenes: false, ..
            } => "Dune 2000 installer (Gruntmods Edition, NSIS)".into(),
            Source::GameFolder { data_dir, .. } => {
                format!("installed Dune 2000 folder (data: {})", data_dir.display())
            }
        }
    }
}

fn ext_is(p: &Path, exts: &[&str]) -> bool {
    p.extension()
        .is_some_and(|e| exts.iter().any(|x| e.eq_ignore_ascii_case(x)))
}

/// OpenD2K's `isDataDir`: DATA.R16 and bin/Templates.bin, ignoring case.
pub fn is_data_dir(dir: &Path) -> bool {
    dir.is_dir()
        && find_child_nocase(dir, "DATA.R16").is_some()
        && find_path_nocase(dir, "bin/Templates.bin").is_some()
}

/// OpenD2K's `normalizeDataDir`: the data folder in or below `dir`.
pub fn normalize_data_dir(dir: &Path) -> Option<PathBuf> {
    if is_data_dir(dir) {
        return Some(dir.to_path_buf());
    }
    [
        "data",
        "Dune 2000/data",
        "game/Dune 2000/data",
        "Dune2000/data",
        "Westwood/Dune2000/data",
    ]
    .iter()
    .filter_map(|s| find_path_nocase(dir, s))
    .find(|p| is_data_dir(p))
}

/// OpenD2K's `cdRootOf`: the folder holding SETUP/SETUP.Z, at the chosen folder or file or up
/// to two levels above it.
pub fn cd_root_of(chosen: &Path) -> Option<PathBuf> {
    let mut dir = if chosen.is_dir() {
        chosen.to_path_buf()
    } else {
        chosen.parent()?.to_path_buf()
    };
    for _ in 0..2 {
        if find_path_nocase(&dir, "SETUP/SETUP.Z").is_some() {
            return Some(dir);
        }
        dir = dir.parent()?.to_path_buf();
    }
    None
}

/// An NSIS installer: "MZ" and the "NullsoftInst" first-header signature in the first 32 MB.
fn is_nsis(path: &Path) -> io::Result<bool> {
    let mut f = File::open(path)?;
    let mut buf = vec![0u8; 1 << 20];
    let mut first = true;
    let mut carry: Vec<u8> = Vec::new();
    for _ in 0..32 {
        let n = f.read(&mut buf)?;
        if n == 0 {
            break;
        }
        if first {
            if n < 2 || &buf[..2] != b"MZ" {
                return Ok(false);
            }
            first = false;
        }
        carry.extend_from_slice(&buf[..n]);
        if carry.windows(12).any(|w| w == b"NullsoftInst") {
            return Ok(true);
        }
        let keep = carry.len().saturating_sub(11);
        carry.drain(..keep);
    }
    Ok(false)
}

fn classify_image(path: &Path) -> Result<Source, String> {
    let mut img = Image::open(path).map_err(|e| format!("cannot read the disc image: {e}"))?;
    if img
        .find("SETUP/SETUP.Z")
        .map_err(|e| e.to_string())?
        .is_some()
    {
        // The image itself, not the .cue: OpenD2K's cue parser matches the FILE name exactly
        // (case and '\' included), which cue sheets made on Windows often get wrong. It reads
        // a raw .bin directly.
        return Ok(Source::PcCd {
            path: img.image_path.clone(),
            form: CdForm::Image {
                volume: img.volume_id.clone(),
                raw: img.is_raw(),
            },
        });
    }
    if let Some(cnf) = img.find("SYSTEM.CNF").map_err(|e| e.to_string())? {
        let text =
            String::from_utf8_lossy(&img.read_small_file(&cnf, 4096).map_err(|e| e.to_string())?)
                .to_string();
        let boot = text
            .lines()
            .find(|l| l.trim_start().to_ascii_uppercase().starts_with("BOOT"))
            .and_then(|l| l.rsplit(['\\', ':']).next())
            .map(|s| s.trim().trim_end_matches(";1").to_string())
            .unwrap_or_else(|| img.volume_id.clone());
        return Ok(Source::Ps1Disc {
            path: path.to_path_buf(),
            boot,
        });
    }
    let names: Vec<String> = img
        .root_entries()
        .map_err(|e| e.to_string())?
        .into_iter()
        .map(|e| e.name)
        .take(12)
        .collect();
    Err(format!(
        "volume {} is neither the Dune 2000 PC CD (no SETUP/SETUP.Z) nor a PlayStation disc (no SYSTEM.CNF); its top level: {}",
        img.volume_id,
        names.join(", ")
    ))
}

pub fn classify(path: &Path) -> Result<Source, String> {
    if !path.exists() {
        return Err(format!("{} does not exist", path.display()));
    }
    if path.is_file() && ext_is(path, &["iso", "cue", "bin", "img"]) {
        return classify_image(path);
    }
    if path.is_file() && ext_is(path, &["exe"]) {
        // A SETUP.EXE on a mounted CD is the CD, not an installer.
        if let Some(root) = cd_root_of(path) {
            return Ok(Source::PcCd {
                path: root,
                form: CdForm::Folder,
            });
        }
        return match is_nsis(path) {
            Ok(true) => {
                let name = path
                    .file_name()
                    .unwrap_or_default()
                    .to_string_lossy()
                    .to_ascii_lowercase();
                Ok(Source::Installer {
                    path: path.to_path_buf(),
                    cutscenes: name.contains("cutscene"),
                })
            }
            Ok(false) => Err(format!(
                "{} is not an NSIS installer (not the Gruntmods Edition)",
                path.display()
            )),
            Err(e) => Err(format!("cannot read {}: {e}", path.display())),
        };
    }
    if path.is_dir() {
        // An installed game wins over a CD folder: it is ready to use as is.
        if let Some(data_dir) = normalize_data_dir(path) {
            return Ok(Source::GameFolder {
                path: path.to_path_buf(),
                data_dir,
            });
        }
        if let Some(root) = cd_root_of(path) {
            return Ok(Source::PcCd {
                path: root,
                form: CdForm::Folder,
            });
        }
        if find_child_nocase(path, "SYSTEM.CNF").is_some() {
            return Err("this looks like a copied PlayStation disc; OpenD2K reads PlayStation cutscenes from a disc image (.bin/.cue/.iso) only".into());
        }
        return Err(format!(
            "{} holds neither a Dune 2000 data folder (DATA.R16 + bin/Templates.bin) nor the PC CD (SETUP/SETUP.Z)",
            path.display()
        ));
    }
    Err(format!(
        "{}: not a disc image, installer or folder",
        path.display()
    ))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::disc::testimg;
    use std::fs;

    #[test]
    fn images() {
        let d = tempfile::tempdir().unwrap();
        let pc = d.path().join("dune.bin");
        fs::write(
            &pc,
            testimg::to_raw(&testimg::build("DUNE2000", &[("SETUP/SETUP.Z", b"x")]), 1),
        )
        .unwrap();
        assert!(matches!(
            classify(&pc).unwrap(),
            Source::PcCd {
                form: CdForm::Image { raw: true, .. },
                ..
            }
        ));

        let ps = d.path().join("ps1.bin");
        let cnf = b"BOOT = cdrom:\\SLUS_009.88;1\r\nTCB = 4\r\n";
        fs::write(
            &ps,
            testimg::to_raw(&testimg::build("DUNE2000", &[("SYSTEM.CNF", cnf)]), 2),
        )
        .unwrap();
        assert_eq!(
            classify(&ps).unwrap(),
            Source::Ps1Disc {
                path: ps.clone(),
                boot: "SLUS_009.88".into()
            }
        );

        let other = d.path().join("other.iso");
        fs::write(&other, testimg::build("MUSIC", &[("TRACK.TXT", b"x")])).unwrap();
        assert!(classify(&other).unwrap_err().contains("neither"));
    }

    #[test]
    fn folders_and_installers() {
        let d = tempfile::tempdir().unwrap();
        // A copied CD, picked at SETUP.EXE or at the root.
        let cd = d.path().join("cd");
        fs::create_dir_all(cd.join("setup")).unwrap();
        fs::write(cd.join("setup/Setup.z"), b"x").unwrap();
        fs::write(cd.join("setup/SETUP.EXE"), b"MZ").unwrap();
        assert_eq!(
            classify(&cd).unwrap(),
            Source::PcCd {
                path: cd.clone(),
                form: CdForm::Folder
            }
        );
        assert_eq!(
            classify(&cd.join("setup/SETUP.EXE")).unwrap(),
            Source::PcCd {
                path: cd.clone(),
                form: CdForm::Folder
            }
        );

        // An installed game.
        let game = d.path().join("Dune 2000");
        fs::create_dir_all(game.join("Data/BIN")).unwrap();
        fs::write(game.join("Data/DATA.R16"), b"x").unwrap();
        fs::write(game.join("Data/BIN/TEMPLATES.BIN"), b"x").unwrap();
        assert_eq!(
            classify(&game).unwrap(),
            Source::GameFolder {
                path: game.clone(),
                data_dir: game.join("Data")
            }
        );
        assert_eq!(normalize_data_dir(d.path()).unwrap(), game.join("Data"));

        // Installers.
        let mut exe = b"MZ".to_vec();
        exe.resize(5000, 0);
        exe.extend_from_slice(b"\xef\xbe\xad\xdeNullsoftInst");
        let gm = d.path().join("Dune 2000 Gruntmods Edition 1.6.7.exe");
        fs::write(&gm, &exe).unwrap();
        assert_eq!(
            classify(&gm).unwrap(),
            Source::Installer {
                path: gm.clone(),
                cutscenes: false
            }
        );
        let cs = d
            .path()
            .join("Dune_2000_English_Cutscene_Installer_1.1_Silent.exe");
        fs::write(&cs, &exe).unwrap();
        assert_eq!(
            classify(&cs).unwrap(),
            Source::Installer {
                path: cs.clone(),
                cutscenes: true
            }
        );
        let junk = d.path().join("junk.exe");
        fs::write(&junk, b"MZjunk").unwrap();
        assert!(classify(&junk).is_err());

        let empty = d.path().join("empty");
        fs::create_dir(&empty).unwrap();
        assert!(classify(&empty).is_err());
    }
}
