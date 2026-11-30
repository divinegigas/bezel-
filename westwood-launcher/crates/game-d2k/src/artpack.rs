//! Art packs from local zip files, installed into `<user dir>/artpacks/<name>/` the way OpenD2K
//! lays them out (src/platform/artpack_download.cpp, src/render/art_pack.cpp):
//! - a pack zip holds `<name>/pack.ini` (or `artpacks/<name>/pack.ini`, or one deeper folder with
//!   a pack.ini); the redesign pack is `opend2k-redesign`;
//! - the 3D extras (reimagined models, photo terrain, ground clutter) have no pack.ini: the zip
//!   holds one folder `<name>/` (or `artpacks/<name>/`) that goes to `artpacks/<name>/`;
//! - the 3D preset is offered only when some `artpacks/<name>/` has a `pack.ini` plus `models/`
//!   and `DATA/` folders (`ArtPack::threeDPack`);
//! - folders starting with '.' are ignored by the game, so staging happens in `.install-<name>`.

use std::fs::{self, File};
use std::io;
use std::path::{Path, PathBuf};
use wl_core::fsops::find_child_nocase;
use wl_core::{Change, Plan};

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ZipPlan {
    pub zip: PathBuf,
    /// The folder name under `artpacks/`.
    pub name: String,
    /// The zip path prefix that maps to `artpacks/<name>/` ("" or ending in '/').
    pub prefix: String,
    pub has_pack_ini: bool,
    pub three_d: bool,
    pub files: usize,
    pub bytes: u64,
}

fn component_names(prefix: &str, names: &[String]) -> (bool, bool) {
    let has = |dir: &str| {
        names.iter().any(|n| {
            n.strip_prefix(prefix)
                .and_then(|rest| {
                    rest.split('/')
                        .next()
                        .map(|first| first.eq_ignore_ascii_case(dir) && rest.contains('/'))
                })
                .unwrap_or(false)
        })
    };
    (has("models"), has("DATA"))
}

pub fn inspect_zip(zip_path: &Path) -> Result<ZipPlan, String> {
    let file =
        File::open(zip_path).map_err(|e| format!("cannot open {}: {e}", zip_path.display()))?;
    let mut ar = zip::ZipArchive::new(file)
        .map_err(|e| format!("{} is not a readable zip: {e}", zip_path.display()))?;
    let mut names = Vec::new();
    let mut sizes = Vec::new();
    for i in 0..ar.len() {
        let f = ar.by_index(i).map_err(|e| e.to_string())?;
        let Some(safe) = f.enclosed_name() else {
            return Err(format!("unsafe path in the zip: {}", f.name()));
        };
        let s = safe.to_string_lossy().replace('\\', "/");
        if !f.is_dir() {
            names.push(s);
            sizes.push(f.size());
        }
    }
    // The shallowest pack.ini decides the pack folder.
    let pack_ini = names
        .iter()
        .filter(|n| {
            n.rsplit('/')
                .next()
                .is_some_and(|b| b.eq_ignore_ascii_case("pack.ini"))
                && n.contains('/')
        })
        .min_by_key(|n| n.matches('/').count());
    let (prefix, has_pack_ini) = match pack_ini {
        Some(p) => (p[..p.rfind('/').unwrap() + 1].to_string(), true),
        None => {
            let strip = if names.iter().all(|n| n.starts_with("artpacks/")) {
                "artpacks/"
            } else {
                ""
            };
            let mut tops: Vec<&str> = names
                .iter()
                .filter_map(|n| n[strip.len()..].split_once('/').map(|(t, _)| t))
                .collect();
            tops.sort_unstable();
            tops.dedup();
            let loose = names.iter().any(|n| !n[strip.len()..].contains('/'));
            match (tops.as_slice(), loose) {
                ([one], false) => (format!("{strip}{one}/"), false),
                _ => {
                    return Err(format!(
                        "{} has no pack.ini and not exactly one top-level folder; not an OpenD2K art pack",
                        zip_path.display()
                    ))
                }
            }
        }
    };
    let name = prefix
        .trim_end_matches('/')
        .rsplit('/')
        .next()
        .unwrap_or("")
        .to_string();
    if name.is_empty() || name.starts_with('.') {
        return Err(format!(
            "{}: pack.ini must be inside a named folder",
            zip_path.display()
        ));
    }
    let (models, data) = component_names(&prefix, &names);
    let (mut files, mut bytes) = (0, 0);
    for (n, s) in names.iter().zip(&sizes) {
        if n.starts_with(&prefix) {
            files += 1;
            bytes += s;
        }
    }
    Ok(ZipPlan {
        zip: zip_path.to_path_buf(),
        name,
        prefix,
        has_pack_ini,
        three_d: has_pack_ini && models && data,
        files,
        bytes,
    })
}

pub fn install_plan(z: &ZipPlan, artpacks: &Path) -> Plan {
    let dest = artpacks.join(&z.name);
    let mut p = Plan::new(format!(
        "Install art pack '{}' from {}",
        z.name,
        z.zip.display()
    ));
    if dest.exists() {
        p.push(Change::Note(format!(
            "replaces the existing {}",
            dest.display()
        )));
    }
    let what = format!(
        "{} files{}{}",
        z.files,
        if z.has_pack_ini {
            ""
        } else {
            ", an extra without pack.ini"
        },
        if z.three_d {
            ", enables the 3D preset"
        } else {
            ""
        }
    );
    p.push(Change::CreateTree {
        path: dest,
        what,
        bytes: Some(z.bytes),
    });
    p
}

/// Unpacks into `artpacks/.install-<name>` and swaps it in. Returns the installed folder.
pub fn install(
    z: &ZipPlan,
    artpacks: &Path,
    progress: &mut dyn FnMut(usize, usize),
) -> io::Result<PathBuf> {
    install_into(z, &artpacks.join(&z.name), &[], progress)
}

/// Unpacks the pack folder of the zip as `dest` (staged next to it as `.install-<name>`, the old
/// copy swapped out only once the new one is complete), adding `extra` files (name, contents).
pub fn install_into(
    z: &ZipPlan,
    dest: &Path,
    extra: &[(&str, String)],
    progress: &mut dyn FnMut(usize, usize),
) -> io::Result<PathBuf> {
    let parent = dest
        .parent()
        .ok_or_else(|| io::Error::other("no parent folder"))?;
    let name = dest
        .file_name()
        .ok_or_else(|| io::Error::other("no folder name"))?
        .to_string_lossy()
        .to_string();
    fs::create_dir_all(parent)?;
    let dest = dest.to_path_buf();
    let stage = parent.join(format!(".install-{name}"));
    let old = parent.join(format!(".old-{name}"));
    for p in [&stage, &old] {
        if p.exists() {
            fs::remove_dir_all(p)?;
        }
    }
    let mut ar = zip::ZipArchive::new(File::open(&z.zip)?).map_err(io::Error::other)?;
    let mut done = 0;
    let result = (|| -> io::Result<()> {
        for i in 0..ar.len() {
            let mut f = ar.by_index(i).map_err(io::Error::other)?;
            let Some(safe) = f.enclosed_name() else {
                continue;
            };
            let s = safe.to_string_lossy().replace('\\', "/");
            let Some(rel) = s.strip_prefix(&z.prefix) else {
                continue;
            };
            if rel.is_empty() || f.is_dir() {
                continue;
            }
            let out = stage.join(rel);
            if let Some(parent) = out.parent() {
                fs::create_dir_all(parent)?;
            }
            io::copy(&mut f, &mut File::create(&out)?)?;
            done += 1;
            progress(done, z.files);
        }
        for (file, text) in extra {
            fs::write(stage.join(file), text)?;
        }
        Ok(())
    })();
    if let Err(e) = result {
        let _ = fs::remove_dir_all(&stage);
        return Err(e);
    }
    if dest.exists() {
        fs::rename(&dest, &old)?;
    }
    fs::rename(&stage, &dest)?;
    if old.exists() {
        let _ = fs::remove_dir_all(&old);
    }
    Ok(dest)
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Installed {
    pub name: String,
    pub has_pack_ini: bool,
    pub three_d: bool,
}

pub fn installed(artpacks: &Path) -> Vec<Installed> {
    let mut out: Vec<Installed> = fs::read_dir(artpacks)
        .into_iter()
        .flatten()
        .flatten()
        .filter(|e| e.path().is_dir())
        .filter_map(|e| {
            let name = e.file_name().to_string_lossy().to_string();
            if name.starts_with('.') {
                return None;
            }
            let p = e.path();
            let has_pack_ini = p.join("pack.ini").is_file();
            let three_d = has_pack_ini
                && find_child_nocase(&p, "models").is_some()
                && find_child_nocase(&p, "DATA").is_some();
            Some(Installed {
                name,
                has_pack_ini,
                three_d,
            })
        })
        .collect();
    out.sort_by(|a, b| a.name.cmp(&b.name));
    out
}

pub fn has_3d_pack(artpacks: &Path) -> bool {
    installed(artpacks).iter().any(|i| i.three_d)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;

    fn make_zip(path: &Path, files: &[&str]) {
        let mut w = zip::ZipWriter::new(File::create(path).unwrap());
        for f in files {
            w.start_file(*f, zip::write::SimpleFileOptions::default())
                .unwrap();
            w.write_all(f.as_bytes()).unwrap();
        }
        w.finish().unwrap();
    }

    #[test]
    fn redesign_pack_installs_and_enables_3d() {
        let d = tempfile::tempdir().unwrap();
        let z = d.path().join("OpenD2K-art-pack-0.0.4.zip");
        make_zip(
            &z,
            &[
                "opend2k-redesign/pack.ini",
                "opend2k-redesign/models/a.glb",
                "opend2k-redesign/DATA/x.png",
            ],
        );
        let plan = inspect_zip(&z).unwrap();
        assert_eq!(
            (
                plan.name.as_str(),
                plan.prefix.as_str(),
                plan.three_d,
                plan.files
            ),
            ("opend2k-redesign", "opend2k-redesign/", true, 3)
        );
        let ap = d.path().join("artpacks");
        assert!(!has_3d_pack(&ap));
        assert!(install_plan(&plan, &ap)
            .render()
            .contains("enables the 3D preset"));
        let dest = install(&plan, &ap, &mut |_, _| {}).unwrap();
        assert_eq!(
            fs::read_to_string(dest.join("models/a.glb")).unwrap(),
            "opend2k-redesign/models/a.glb"
        );
        assert!(has_3d_pack(&ap));
        // Reinstall replaces it.
        install(&plan, &ap, &mut |_, _| {}).unwrap();
        assert_eq!(installed(&ap).len(), 1);
    }

    #[test]
    fn layouts() {
        let d = tempfile::tempdir().unwrap();
        let z = d.path().join("a.zip");
        make_zip(&z, &["artpacks/hd/pack.ini", "artpacks/hd/UNITS/x.png"]);
        let p = inspect_zip(&z).unwrap();
        assert_eq!(
            (p.name.as_str(), p.prefix.as_str(), p.three_d),
            ("hd", "artpacks/hd/", false)
        );

        make_zip(
            &z,
            &[
                "ground-clutter/clutter/clutter.ini",
                "ground-clutter/clutter/a.glb",
            ],
        );
        let p = inspect_zip(&z).unwrap();
        assert_eq!((p.name.as_str(), p.has_pack_ini), ("ground-clutter", false));

        make_zip(&z, &["a/x.txt", "b/y.txt"]);
        assert!(inspect_zip(&z).is_err());
        make_zip(&z, &["pack.ini"]);
        assert!(inspect_zip(&z).is_err());
    }
}
