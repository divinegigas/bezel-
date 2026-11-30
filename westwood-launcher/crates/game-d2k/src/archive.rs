//! The offline archive: a local copy of everything OpenD2K would otherwise download, made once
//! with `packaging/fetch-offline-archive.sh` while online:
//!
//! ```text
//! offline-archive/
//!   opend2k-0.0.4/
//!     OpenD2K-0.0.4-linux-x86_64.tar.gz   the game (what the AppImage is built from)
//!     artpack-manifest.json                the release's art pack list: names, versions, SHA-256
//!     OpenD2K-redesign-pack-0.0.4.zip      ... and the extras the manifest lists
//!     SHA256SUMS
//! ```
//!
//! Packs are installed the way OpenD2K's own download does it (src/platform/artpack_download.cpp):
//! into `<user dir>/artpacks/<manifest name>/`, or `<user dir>/Voices/ru-ai/` for an
//! `"install": "ai-voices"` extra, with an `installed.ini` (name, version, sha256, licence) and a
//! copy of the manifest, so the game's Art pack page shows them as installed and current. Every
//! zip's SHA-256 is checked against the manifest before anything is unpacked.

use crate::artpack;
use crate::paths::Layout;
use sha2::{Digest, Sha256};
use std::fs::{self, File};
use std::io::{self, Read};
use std::path::{Path, PathBuf};
use wl_core::{Change, Plan};

pub const MANIFEST: &str = "artpack-manifest.json";

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Target {
    ArtPacks,
    AiVoices,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Item {
    pub name: String,
    pub title: String,
    pub version: String,
    pub zip: PathBuf,
    pub size: u64,
    pub sha256: String,
    pub licence: String,
    /// The main pack (the others are extras).
    pub main: bool,
    /// Part of the 3D set ("Get all for 3D" in the game: the main pack and the for3d extras).
    pub for3d: bool,
    pub target: Target,
}

impl Item {
    pub fn present(&self) -> bool {
        self.zip.is_file()
    }

    pub fn dest(&self, layout: &Layout) -> PathBuf {
        match self.target {
            Target::ArtPacks => layout.artpacks().join(&self.name),
            Target::AiVoices => layout.user_dir.join("Voices").join("ru-ai"),
        }
    }

    /// The installed version: installed.ini (OpenD2K's download, or this launcher), else pack.ini.
    pub fn installed_version(&self, layout: &Layout) -> Option<String> {
        let dest = self.dest(layout);
        if !dest.is_dir() {
            return None;
        }
        for f in ["installed.ini", "pack.ini"] {
            if let Some(v) = ini_value(&dest.join(f), "version") {
                return Some(v);
            }
        }
        Some(String::new()) // installed by hand, version unknown
    }

    pub fn up_to_date(&self, layout: &Layout) -> bool {
        self.installed_version(layout).as_deref() == Some(self.version.as_str())
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Archive {
    pub dir: PathBuf,
    pub version: String,
    pub items: Vec<Item>,
    /// The game's Linux release tarball, when archived.
    pub tarball: Option<PathBuf>,
    manifest_text: String,
}

fn ini_value(file: &Path, key: &str) -> Option<String> {
    let text = fs::read_to_string(file).ok()?;
    text.lines().find_map(|l| {
        let (k, v) = l.split_once('=')?;
        (k.trim() == key)
            .then(|| v.trim().to_string())
            .filter(|v| !v.is_empty())
    })
}

fn parse_item(v: &serde_json::Value, dir: &Path, main: bool) -> Option<Item> {
    let s = |k: &str| v.get(k).and_then(|x| x.as_str()).unwrap_or("").to_string();
    let name = s("name");
    let file = s("file");
    // Names become folder names: nothing that could leave artpacks/.
    let safe = |n: &str| !n.is_empty() && !n.starts_with('.') && !n.contains(['/', '\\']);
    if !safe(&name) || !safe(&file) {
        return None;
    }
    Some(Item {
        title: if s("title").is_empty() {
            name.clone()
        } else {
            s("title")
        },
        version: s("version"),
        zip: dir.join(&file),
        size: v.get("size").and_then(|x| x.as_u64()).unwrap_or(0),
        sha256: s("sha256").to_ascii_lowercase(),
        licence: s("licence"),
        main,
        for3d: main || v.get("for3d").and_then(|x| x.as_bool()).unwrap_or(false),
        target: if s("install") == "ai-voices" {
            Target::AiVoices
        } else {
            Target::ArtPacks
        },
        name,
    })
}

impl Archive {
    /// Reads one archived release folder (the one holding artpack-manifest.json).
    pub fn load(dir: &Path) -> Result<Archive, String> {
        let text = fs::read_to_string(dir.join(MANIFEST))
            .map_err(|e| format!("{}: {e}", dir.join(MANIFEST).display()))?;
        let v: serde_json::Value =
            serde_json::from_str(&text).map_err(|e| format!("{MANIFEST}: {e}"))?;
        let mut items = Vec::new();
        items.extend(parse_item(&v, dir, true));
        if let Some(extras) = v.get("extras").and_then(|e| e.as_array()) {
            items.extend(extras.iter().filter_map(|x| parse_item(x, dir, false)));
        }
        let version = v
            .get("version")
            .and_then(|x| x.as_str())
            .unwrap_or("")
            .to_string();
        let tarball = fs::read_dir(dir)
            .into_iter()
            .flatten()
            .flatten()
            .map(|e| e.path())
            .find(|p| {
                p.file_name()
                    .is_some_and(|n| n.to_string_lossy().ends_with("-linux-x86_64.tar.gz"))
            });
        Ok(Archive {
            dir: dir.to_path_buf(),
            version,
            items,
            tarball,
            manifest_text: text,
        })
    }

    pub fn item(&self, name: &str) -> Option<&Item> {
        self.items.iter().find(|i| i.name == name)
    }
}

/// Where archives are looked for: the configured folder, `$OPEND2K_ARCHIVE`, `offline-archive`
/// next to the AppImage file (`$APPIMAGE`) or next to / above the launcher, and
/// `~/Games/offline-archive`, then the copy inside the AppImage. Each may be a release folder itself or hold `opend2k-*` folders.
pub fn candidates(configured: Option<&Path>) -> Vec<PathBuf> {
    let mut c = Vec::new();
    c.extend(configured.map(Path::to_path_buf));
    c.extend(std::env::var_os("OPEND2K_ARCHIVE").map(PathBuf::from));
    if let Some(app) = std::env::var_os("APPIMAGE").map(PathBuf::from) {
        c.extend(app.parent().map(|d| d.join("offline-archive")));
    }
    if let Some(dir) = std::env::current_exe()
        .ok()
        .and_then(|e| e.parent().map(Path::to_path_buf))
    {
        c.push(dir.join("offline-archive"));
        c.extend(dir.parent().map(|d| d.join("offline-archive")));
    }
    c.extend(std::env::var_os("HOME").map(|h| PathBuf::from(h).join("Games/offline-archive")));
    // Where the window's Download button puts them.
    c.push(crate::download::archive_root(None));
    // The copy bundled inside the AppImage (build-appimage.sh --with-art).
    c.extend(std::env::var_os("APPDIR").map(|d| PathBuf::from(d).join("offline-archive")));
    c
}

/// The newest archived release found (by version, then folder name).
pub fn find(configured: Option<&Path>) -> Option<Archive> {
    let mut found: Vec<Archive> = Vec::new();
    for c in candidates(configured) {
        if c.join(MANIFEST).is_file() {
            found.extend(Archive::load(&c).ok());
        } else if let Ok(rd) = fs::read_dir(&c) {
            for e in rd.flatten() {
                if e.file_name().to_string_lossy().starts_with("opend2k-")
                    && e.path().join(MANIFEST).is_file()
                {
                    found.extend(Archive::load(&e.path()).ok());
                }
            }
        }
        if !found.is_empty() {
            break; // the first place that has one wins
        }
    }
    found.sort_by(|a, b| {
        version_key(&a.version)
            .cmp(&version_key(&b.version))
            .then(a.dir.cmp(&b.dir))
    });
    found.pop()
}

fn version_key(v: &str) -> Vec<u64> {
    v.split('.').map(|p| p.parse().unwrap_or(0)).collect()
}

pub fn sha256_file(path: &Path, progress: &mut dyn FnMut(u64, u64)) -> io::Result<String> {
    let total = path.metadata()?.len();
    let mut f = File::open(path)?;
    let mut h = Sha256::new();
    let mut buf = vec![0u8; 1 << 20];
    let mut done = 0u64;
    loop {
        let n = f.read(&mut buf)?;
        if n == 0 {
            break;
        }
        h.update(&buf[..n]);
        done += n as u64;
        progress(done, total);
    }
    Ok(h.finalize().iter().map(|b| format!("{b:02x}")).collect())
}

pub fn install_plan(archive: &Archive, items: &[&Item], layout: &Layout) -> Plan {
    let mut p = Plan::new(format!(
        "Install from the offline archive {}",
        archive.dir.display()
    ));
    for i in items {
        let dest = i.dest(layout);
        if dest.exists() {
            p.push(Change::Note(format!(
                "replaces the existing {}",
                dest.display()
            )));
        }
        p.push(Change::CreateTree {
            path: dest,
            what: format!(
                "{} {}, checked against its SHA-256 first",
                i.title, i.version
            ),
            bytes: Some(i.size),
        });
    }
    p
}

/// What an archive install reports.
pub enum Progress<'a> {
    Checking(&'a Item, f32),
    Unpacking(&'a Item, f32),
}

/// Verifies and installs one item. Returns the installed folder.
pub fn install(
    archive: &Archive,
    item: &Item,
    layout: &Layout,
    progress: &mut dyn FnMut(Progress),
) -> Result<PathBuf, String> {
    if !item.present() {
        return Err(format!("{} is not in the archive", item.zip.display()));
    }
    let dest = item.dest(layout);
    if item.target == Target::AiVoices && dest.exists() && !dest.join("installed.ini").exists() {
        return Err(format!(
            "{} holds a voice set that was not installed from a release; move it away first",
            dest.display()
        ));
    }
    let sum = sha256_file(&item.zip, &mut |d, t| {
        progress(Progress::Checking(item, d as f32 / t.max(1) as f32))
    })
    .map_err(|e| format!("cannot read {}: {e}", item.zip.display()))?;
    if !item.sha256.is_empty() && sum != item.sha256 {
        return Err(format!(
            "{} is damaged: SHA-256 {sum}, the manifest says {}",
            item.zip.display(),
            item.sha256
        ));
    }
    let z = artpack::inspect_zip(&item.zip)?;
    if item.main && !z.has_pack_ini {
        return Err(format!("{} has no pack.ini", item.zip.display()));
    }
    let installed_ini = format!(
        "; written by westwood-launcher from the offline archive (as OpenD2K's art pack download does)\n\
         name={}\nversion={}\nsha256={}\nlicence={}\n",
        item.name, item.version, item.sha256, item.licence
    );
    artpack::install_into(
        &z,
        &dest,
        &[
            ("installed.ini", installed_ini),
            (MANIFEST, archive.manifest_text.clone()),
        ],
        &mut |d, t| progress(Progress::Unpacking(item, d as f32 / t.max(1) as f32)),
    )
    .map_err(|e| format!("unpacking {} failed: {e}", item.zip.display()))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write;

    fn zip(path: &Path, files: &[&str]) -> String {
        let mut w = zip::ZipWriter::new(File::create(path).unwrap());
        for f in files {
            w.start_file(*f, zip::write::SimpleFileOptions::default())
                .unwrap();
            w.write_all(f.as_bytes()).unwrap();
        }
        w.finish().unwrap();
        sha256_file(path, &mut |_, _| {}).unwrap()
    }

    #[test]
    fn archive_round_trip() {
        let d = tempfile::tempdir().unwrap();
        let rel = d.path().join("offline-archive/opend2k-0.0.4");
        fs::create_dir_all(&rel).unwrap();
        let main = zip(
            &rel.join("main.zip"),
            &[
                "opend2k-redesign/pack.ini",
                "opend2k-redesign/models/a.glb",
                "opend2k-redesign/DATA/b",
            ],
        );
        let clutter = zip(&rel.join("clutter.zip"), &["ground-clutter/clutter/x.glb"]);
        let voices = zip(&rel.join("voices.zip"), &["ru-ai-voices/GAMESFX/A.AUD"]);
        fs::write(rel.join("OpenD2K-0.0.4-linux-x86_64.tar.gz"), b"t").unwrap();
        let manifest = format!(
            r#"{{"name":"opend2k-redesign","title":"Redesign","version":"0.0.4","file":"main.zip","size":1,"sha256":"{main}","licence":"cc",
               "extras":[{{"name":"ground-clutter","version":"0.0.4","file":"clutter.zip","sha256":"{clutter}","for3d":true}},
                         {{"name":"ru-ai-voices","version":"0.0.4","file":"voices.zip","sha256":"{voices}","install":"ai-voices"}},
                         {{"name":"../evil","file":"x.zip"}},
                         {{"name":"photo-terrain","version":"0.0.4","file":"missing.zip","sha256":"00","for3d":true}}]}}"#
        );
        fs::write(rel.join(MANIFEST), manifest).unwrap();

        let a = find(Some(&d.path().join("offline-archive"))).unwrap();
        assert_eq!(a.version, "0.0.4");
        assert!(a.tarball.is_some());
        assert_eq!(a.items.len(), 4, "the unsafe name is dropped");
        assert!(!a.item("photo-terrain").unwrap().present());

        let layout = Layout::new(Some(&d.path().join("user")));
        let items: Vec<&Item> = a.items.iter().filter(|i| i.present()).collect();
        assert!(install_plan(&a, &items, &layout)
            .render()
            .contains("SHA-256"));
        for i in &items {
            assert!(!i.up_to_date(&layout));
            install(&a, i, &layout, &mut |_| {}).unwrap();
            assert!(i.up_to_date(&layout), "{}", i.name);
        }
        assert!(artpack::has_3d_pack(&layout.artpacks()));
        assert!(layout
            .artpacks()
            .join("ground-clutter/clutter/x.glb")
            .is_file());
        assert!(layout.user_dir.join("Voices/ru-ai/GAMESFX/A.AUD").is_file());
        assert!(layout
            .artpacks()
            .join("opend2k-redesign")
            .join(MANIFEST)
            .is_file());

        // A damaged zip is refused before anything is unpacked.
        fs::write(rel.join("clutter.zip"), b"broken").unwrap();
        let e = install(&a, a.item("ground-clutter").unwrap(), &layout, &mut |_| {}).unwrap_err();
        assert!(e.contains("damaged"), "{e}");
        assert!(layout
            .artpacks()
            .join("ground-clutter/clutter/x.glb")
            .is_file());

        // A voice set made by the player is never replaced.
        let v = layout.user_dir.join("Voices/ru-ai/installed.ini");
        fs::remove_file(v).unwrap();
        assert!(install(&a, a.item("ru-ai-voices").unwrap(), &layout, &mut |_| {}).is_err());
    }
}
