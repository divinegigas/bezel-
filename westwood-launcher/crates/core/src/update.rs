//! Updating the launcher AppImage from the project's GitHub releases, when the user presses
//! "Check for updates".
//!
//! The repository also publishes other apps (Bezel Builder uses plain `v*` tags and GitHub's
//! "latest release"), so launcher releases are told apart by their tag prefix
//! (`opend2k-launcher-v1.2.3`) and are never marked "latest". Each carries the AppImage under a
//! fixed name plus its `.sha256`. The new AppImage is downloaded next to the running one,
//! checked, made executable and swapped in atomically; the running copy keeps working until it
//! is restarted.

use crate::net;
use std::path::{Path, PathBuf};

pub const REPO: &str = "divinegigas/bezel-";

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Channel {
    /// GitHub `owner/name`.
    pub repo: String,
    /// The tag prefix before the version: "opend2k-launcher-v".
    pub tag_prefix: String,
    /// The AppImage asset's name in each release.
    pub asset: String,
}

impl Channel {
    pub fn opend2k_launcher() -> Self {
        Channel {
            repo: REPO.into(),
            tag_prefix: "opend2k-launcher-v".into(),
            asset: "OpenD2K-Launcher-x86_64.AppImage".into(),
        }
    }

    /// The releases API URL (`$WL_UPDATE_URL` overrides it, for tests).
    pub fn api_url(&self) -> String {
        std::env::var("WL_UPDATE_URL").unwrap_or_else(|_| {
            format!(
                "https://api.github.com/repos/{}/releases?per_page=100",
                self.repo
            )
        })
    }

    pub fn releases_page(&self) -> String {
        format!("https://github.com/{}/releases", self.repo)
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Release {
    pub version: String,
    pub notes: String,
    pub page: String,
    pub url: String,
    pub size: u64,
    pub sha256_url: Option<String>,
}

pub fn parse_version(v: &str) -> Vec<u64> {
    v.trim()
        .trim_start_matches('v')
        .split(['.', '-', '+'])
        .map_while(|p| p.parse().ok())
        .collect()
}

pub fn is_newer(remote: &str, local: &str) -> bool {
    parse_version(remote) > parse_version(local)
}

/// The newest launcher release in a GitHub releases list (JSON), if any.
pub fn newest(json: &str, ch: &Channel) -> Result<Option<Release>, String> {
    let v: serde_json::Value =
        serde_json::from_str(json).map_err(|e| format!("unexpected answer from GitHub: {e}"))?;
    let list = v
        .as_array()
        .ok_or("unexpected answer from GitHub (not a list of releases)")?;
    let mut best: Option<Release> = None;
    for r in list {
        if r["draft"].as_bool().unwrap_or(false) || r["prerelease"].as_bool().unwrap_or(false) {
            continue;
        }
        let Some(version) = r["tag_name"]
            .as_str()
            .and_then(|t| t.strip_prefix(&ch.tag_prefix))
        else {
            continue;
        };
        let assets = r["assets"].as_array().cloned().unwrap_or_default();
        let find = |name: &str| assets.iter().find(|a| a["name"].as_str() == Some(name));
        let Some(app) = find(&ch.asset) else { continue };
        let rel = Release {
            version: version.to_string(),
            notes: r["body"].as_str().unwrap_or("").trim().to_string(),
            page: r["html_url"]
                .as_str()
                .map(str::to_string)
                .unwrap_or_else(|| ch.releases_page()),
            url: app["browser_download_url"]
                .as_str()
                .unwrap_or("")
                .to_string(),
            size: app["size"].as_u64().unwrap_or(0),
            sha256_url: find(&format!("{}.sha256", ch.asset))
                .and_then(|a| a["browser_download_url"].as_str())
                .map(str::to_string),
        };
        if !rel.url.is_empty()
            && best
                .as_ref()
                .is_none_or(|b| is_newer(&rel.version, &b.version))
        {
            best = Some(rel);
        }
    }
    Ok(best)
}

/// Asks GitHub for the newest release; Some only when it is newer than `current`.
pub fn check(ch: &Channel, current: &str) -> Result<Option<Release>, String> {
    let rel = newest(&net::get_text(&ch.api_url())?, ch)?;
    Ok(rel.filter(|r| is_newer(&r.version, current)))
}

/// The AppImage this process runs from (`$APPIMAGE`), if any.
pub fn running_appimage() -> Option<PathBuf> {
    std::env::var_os("APPIMAGE")
        .map(PathBuf::from)
        .filter(|p| p.is_file())
}

/// Downloads `rel` next to `target`, checks its SHA-256 and that it is an executable, and puts
/// it in `target`'s place. The old file is replaced atomically.
pub fn install(
    rel: &Release,
    target: &Path,
    progress: &mut dyn FnMut(u64, Option<u64>),
) -> Result<(), String> {
    use std::os::unix::fs::PermissionsExt;
    let dir = target.parent().ok_or("the AppImage has no folder")?;
    let name = target
        .file_name()
        .ok_or("the AppImage has no name")?
        .to_string_lossy();
    let tmp = dir.join(format!(".{name}.update"));
    let expected = match &rel.sha256_url {
        Some(u) => Some(
            net::get_text(u)?
                .split_whitespace()
                .next()
                .unwrap_or("")
                .to_ascii_lowercase(),
        ),
        None => None,
    };
    let result = (|| {
        net::fetch(&rel.url, &tmp, Some(rel.size).filter(|s| *s > 0), progress)?;
        if let Some(want) = &expected {
            let got = net::sha256_file(&tmp, &mut |_, _| {}).map_err(|e| e.to_string())?;
            if &got != want {
                return Err(format!(
                    "the download is damaged (SHA-256 {got}, expected {want}); nothing was changed"
                ));
            }
        }
        let mut head = [0u8; 4];
        use std::io::Read;
        std::fs::File::open(&tmp)
            .and_then(|mut f| f.read_exact(&mut head))
            .map_err(|e| e.to_string())?;
        if &head != b"\x7fELF" {
            return Err("the download is not an AppImage; nothing was changed".into());
        }
        let mode = target
            .metadata()
            .map(|m| m.permissions().mode())
            .unwrap_or(0o755)
            | 0o111;
        std::fs::set_permissions(&tmp, std::fs::Permissions::from_mode(mode))
            .map_err(|e| e.to_string())?;
        std::fs::rename(&tmp, target)
            .map_err(|e| format!("cannot replace {}: {e}", target.display()))
    })();
    if result.is_err() {
        let _ = std::fs::remove_file(&tmp);
        let mut part = tmp.into_os_string();
        part.push(".part");
        let _ = std::fs::remove_file(PathBuf::from(part));
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn versions() {
        assert!(is_newer("0.2.0", "0.1.9"));
        assert!(is_newer("0.10.0", "0.9.0"));
        assert!(!is_newer("0.1.0", "0.1.0"));
        assert!(!is_newer("0.1.0", "0.2.0"));
    }

    #[test]
    fn picks_newest_launcher_release_only() {
        let ch = Channel::opend2k_launcher();
        let json = r#"[
          {"tag_name":"v0.3.1","draft":false,"prerelease":false,"assets":[{"name":"Bezel_Builder-x86_64.AppImage","browser_download_url":"b"}]},
          {"tag_name":"opend2k-launcher-v0.3.0","draft":false,"prerelease":false,"body":"notes","html_url":"p",
           "assets":[{"name":"OpenD2K-Launcher-x86_64.AppImage","browser_download_url":"u3","size":5},
                     {"name":"OpenD2K-Launcher-x86_64.AppImage.sha256","browser_download_url":"s3"}]},
          {"tag_name":"opend2k-launcher-v0.4.0","draft":true,"prerelease":false,"assets":[{"name":"OpenD2K-Launcher-x86_64.AppImage","browser_download_url":"u4"}]},
          {"tag_name":"opend2k-launcher-v0.2.0","draft":false,"prerelease":false,"assets":[{"name":"OpenD2K-Launcher-x86_64.AppImage","browser_download_url":"u2"}]}
        ]"#;
        let r = newest(json, &ch).unwrap().unwrap();
        assert_eq!(
            (r.version.as_str(), r.url.as_str(), r.sha256_url.as_deref()),
            ("0.3.0", "u3", Some("s3"))
        );
        assert_eq!(newest("[]", &ch).unwrap(), None);
        assert!(newest("{}", &ch).is_err());
    }
}
