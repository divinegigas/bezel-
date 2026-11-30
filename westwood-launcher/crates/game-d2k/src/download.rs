//! Downloading the art packs from OpenD2K's GitHub release, from the window, only when the
//! player presses the button. The zips are kept as the offline archive (the backup), checked
//! against the SHA-256 in the release's manifest, and then installed with `archive::install`.
//!
//! Uses the system's `curl` (always on Fedora), so system certificates and proxy settings apply.

use crate::archive::{self, Archive, MANIFEST};
use crate::paths::Layout;
use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::thread;
use std::time::Duration;
use wl_core::{Change, Plan};

pub const RELEASES: &str = "https://github.com/OpenD2K/opend2k/releases/download";

/// The OpenD2K version inside the running AppImage (written by build-appimage.sh), or
/// `$OPEND2K_VERSION`.
pub fn bundled_game_version() -> Option<String> {
    if let Some(v) = std::env::var_os("OPEND2K_VERSION") {
        return Some(v.to_string_lossy().trim().to_string()).filter(|v| !v.is_empty());
    }
    let dir = std::env::var_os("APPDIR")?;
    let v = fs::read_to_string(PathBuf::from(dir).join("opend2k-version")).ok()?;
    Some(v.trim().to_string()).filter(|v| !v.is_empty())
}

/// Where downloads go: the configured archive folder, else
/// `~/.local/share/westwood-launcher/offline-archive` (wherever the AppImage itself is kept).
pub fn archive_root(configured: Option<&Path>) -> PathBuf {
    configured.map(Path::to_path_buf).unwrap_or_else(|| {
        wl_core::xdg::data_home()
            .join("westwood-launcher")
            .join("offline-archive")
    })
}

pub fn release_dir(root: &Path, version: &str) -> PathBuf {
    root.join(format!("opend2k-{version}"))
}

/// The plan shown before downloading the 3D art (the exact files and sizes come from the
/// release's manifest, fetched as the first step).
pub fn plan_3d(version: &str, dir: &Path, layout: &Layout) -> Plan {
    let mut p = Plan::new(format!("Download and install the OpenD2K {version} 3D art"));
    p.push(Change::Note(format!(
        "downloads from {RELEASES}/v{version}/: artpack-manifest.json, then the redesign pack and the 3D extras \
         (Reimagined models, photo terrain, ground clutter), about 1 GB"
    )));
    p.push(Change::CreateTree {
        path: dir.to_path_buf(),
        what: "the downloaded zips, kept as your offline backup; each checked against the release's SHA-256".into(),
        bytes: Some(1_036_000_000),
    });
    p.push(Change::CreateTree {
        path: layout.artpacks(),
        what:
            "the packs unpacked: opend2k-redesign, models-reimagined, photo-terrain, ground-clutter"
                .into(),
        bytes: Some(1_180_000_000),
    });
    p.push(Change::Note(
        "files already downloaded and intact are not fetched again".into(),
    ));
    p
}

pub enum Event {
    Status(String),
    /// Fraction of the current file, and a short text ("123 / 579 MB").
    Progress(f32, String),
}

/// Downloads `url` to `out` (via `out.part`, resumed if a part exists). `size` (if known) drives
/// the progress.
pub fn fetch(
    url: &str,
    out: &Path,
    size: Option<u64>,
    ev: &mut dyn FnMut(Event),
) -> Result<(), String> {
    if let Some(dir) = out.parent() {
        fs::create_dir_all(dir).map_err(|e| format!("cannot create {}: {e}", dir.display()))?;
    }
    let mut part = out.as_os_str().to_owned();
    part.push(".part");
    let part = PathBuf::from(part);
    let mut child = Command::new("curl")
        .args([
            "-fL",
            "-sS",
            "--retry",
            "3",
            "--connect-timeout",
            "30",
            "-C",
            "-",
            "-o",
        ])
        .arg(&part)
        .arg(url)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("cannot run curl (needed for downloads): {e}"))?;
    let status = loop {
        if let Some(st) = child.try_wait().map_err(|e| e.to_string())? {
            break st;
        }
        let got = part.metadata().map(|m| m.len()).unwrap_or(0);
        match size {
            Some(t) if t > 0 => ev(Event::Progress(
                (got as f32 / t as f32).min(1.0),
                format!("{} / {} MB", got >> 20, t >> 20),
            )),
            _ => ev(Event::Progress(0.0, format!("{} MB", got >> 20))),
        }
        thread::sleep(Duration::from_millis(250));
    };
    if !status.success() {
        let mut err = String::new();
        if let Some(mut e) = child.stderr.take() {
            use std::io::Read;
            let _ = e.read_to_string(&mut err);
        }
        // "range not satisfiable" after a complete earlier download: start over once.
        if status.code() == Some(33) {
            let _ = fs::remove_file(&part);
            return fetch(url, out, size, ev);
        }
        return Err(format!("download of {url} failed: {}", err.trim()));
    }
    fs::rename(&part, out).map_err(|e| e.to_string())
}

fn intact(path: &Path, sha: &str) -> bool {
    path.is_file()
        && !sha.is_empty()
        && archive::sha256_file(path, &mut |_, _| {}).is_ok_and(|s| s == sha)
}

/// Downloads the manifest and every 3D pack not already in `dir` (or damaged there). Returns
/// the archive, ready for `archive::install`.
pub fn download_3d(
    version: &str,
    dir: &Path,
    ev: &mut dyn FnMut(Event),
) -> Result<Archive, String> {
    let base = format!("{RELEASES}/v{version}");
    ev(Event::Status("Downloading the art pack list".into()));
    fetch(&format!("{base}/{MANIFEST}"), &dir.join(MANIFEST), None, ev)?;
    let a = Archive::load(dir)?;
    for i in a.items.iter().filter(|i| i.for3d) {
        if intact(&i.zip, &i.sha256) {
            ev(Event::Status(format!("{} is already downloaded", i.title)));
            continue;
        }
        let file = i
            .zip
            .file_name()
            .unwrap_or_default()
            .to_string_lossy()
            .to_string();
        ev(Event::Status(format!(
            "Downloading {} ({} MB)",
            i.title,
            i.size >> 20
        )));
        fetch(&format!("{base}/{file}"), &i.zip, Some(i.size), ev)?;
        ev(Event::Status(format!("Checking {}", i.title)));
        let sum = archive::sha256_file(&i.zip, &mut |d, t| {
            ev(Event::Progress(
                d as f32 / t.max(1) as f32,
                "checking".into(),
            ))
        })
        .map_err(|e| e.to_string())?;
        if sum != i.sha256 {
            let _ = fs::remove_file(&i.zip);
            return Err(format!("{file} arrived damaged (SHA-256 {sum}, expected {}); press the button again to retry", i.sha256));
        }
    }
    Archive::load(dir)
}
