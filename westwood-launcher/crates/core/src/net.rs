//! Downloads with the system's `curl` (always present on Fedora), so the system's certificates
//! and proxy settings apply and no TLS stack is bundled. Used only when the user presses a
//! button (art packs, update check); the launcher never goes online on its own.

use std::fs;
use std::io::Read;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::thread;
use std::time::Duration;

/// Identifies the launcher to GitHub's API (which requires a User-Agent); no personal details.
pub const USER_AGENT: &str = concat!("westwood-launcher/", env!("CARGO_PKG_VERSION"));

fn curl() -> Command {
    let mut c = Command::new("curl");
    c.args([
        "-fL",
        "-sS",
        "--retry",
        "3",
        "--connect-timeout",
        "30",
        "-A",
        USER_AGENT,
    ]);
    c.stdin(Stdio::null());
    c
}

/// A small text resource (an API answer, a checksum file).
pub fn get_text(url: &str) -> Result<String, String> {
    let out = curl()
        .args([
            "--max-time",
            "60",
            "-H",
            "Accept: application/vnd.github+json",
            url,
        ])
        .output()
        .map_err(|e| format!("cannot run curl (needed for downloads): {e}"))?;
    if !out.status.success() {
        return Err(format!(
            "{url}: {}",
            String::from_utf8_lossy(&out.stderr).trim()
        ));
    }
    String::from_utf8(out.stdout).map_err(|e| e.to_string())
}

/// Downloads `url` to `out` through `out.part` (resumed when a part is there), calling
/// `progress(bytes so far, expected size)` about four times a second.
pub fn fetch(
    url: &str,
    out: &Path,
    size: Option<u64>,
    progress: &mut dyn FnMut(u64, Option<u64>),
) -> Result<(), String> {
    if let Some(dir) = out.parent() {
        fs::create_dir_all(dir).map_err(|e| format!("cannot create {}: {e}", dir.display()))?;
    }
    let mut part = out.as_os_str().to_owned();
    part.push(".part");
    let part = PathBuf::from(part);
    let mut child = curl()
        .args(["-C", "-", "-o"])
        .arg(&part)
        .arg(url)
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .spawn()
        .map_err(|e| format!("cannot run curl (needed for downloads): {e}"))?;
    let status = loop {
        if let Some(st) = child.try_wait().map_err(|e| e.to_string())? {
            break st;
        }
        progress(part.metadata().map(|m| m.len()).unwrap_or(0), size);
        thread::sleep(Duration::from_millis(250));
    };
    if !status.success() {
        let mut err = String::new();
        if let Some(mut e) = child.stderr.take() {
            let _ = e.read_to_string(&mut err);
        }
        // 33 = "range not satisfiable": a stale complete part; start over once.
        if status.code() == Some(33) && part.exists() {
            let _ = fs::remove_file(&part);
            return fetch(url, out, size, progress);
        }
        return Err(format!("download of {url} failed: {}", err.trim()));
    }
    fs::rename(&part, out).map_err(|e| e.to_string())
}

/// Lower-case hex SHA-256 of a file.
pub fn sha256_file(path: &Path, progress: &mut dyn FnMut(u64, u64)) -> std::io::Result<String> {
    use sha2::{Digest, Sha256};
    let total = path.metadata()?.len();
    let mut f = fs::File::open(path)?;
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
