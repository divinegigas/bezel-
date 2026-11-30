//! The OpenD2K binary and the system's Vulkan support.

use std::env;
use std::path::{Path, PathBuf};

fn executable(p: &Path) -> bool {
    use std::os::unix::fs::PermissionsExt;
    p.metadata()
        .map(|m| m.is_file() && m.permissions().mode() & 0o111 != 0)
        .unwrap_or(false)
}

/// Where `d2k` is looked for, in order: the configured path, `$OPEND2K_BIN`, `$APPDIR/opend2k/d2k`
/// (inside the AppImage), `opend2k/d2k` next to or one level above the launcher, then `$PATH`.
pub fn binary_candidates(configured: Option<&Path>) -> Vec<PathBuf> {
    let mut c = Vec::new();
    if let Some(p) = configured {
        c.push(p.to_path_buf());
    }
    if let Some(p) = env::var_os("OPEND2K_BIN") {
        c.push(PathBuf::from(p));
    }
    if let Some(appdir) = env::var_os("APPDIR") {
        c.push(PathBuf::from(appdir).join("opend2k/d2k"));
    }
    if let Some(dir) = env::current_exe()
        .ok()
        .and_then(|e| e.parent().map(Path::to_path_buf))
    {
        c.push(dir.join("opend2k/d2k"));
        if let Some(up) = dir.parent() {
            c.push(up.join("opend2k/d2k"));
        }
    }
    if let Some(path) = env::var_os("PATH") {
        c.extend(env::split_paths(&path).map(|d| d.join("d2k")));
    }
    c
}

pub fn find_binary(configured: Option<&Path>) -> Option<PathBuf> {
    binary_candidates(configured)
        .into_iter()
        .find(|p| executable(p))
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Vulkan {
    /// The loader and at least one driver (ICD) manifest were found.
    Available {
        drivers: Vec<String>,
    },
    Missing(String),
}

/// A file-system check (no GPU access): the Vulkan loader library and an ICD manifest. Good
/// enough to warn before choosing 3D (2D modes do not need Vulkan).
pub fn vulkan() -> Vulkan {
    let lib_dirs = [
        "/usr/lib64",
        "/usr/lib",
        "/usr/lib/x86_64-linux-gnu",
        "/lib64",
        "/lib/x86_64-linux-gnu",
        "/usr/local/lib",
    ];
    let loader = lib_dirs
        .iter()
        .any(|d| Path::new(d).join("libvulkan.so.1").exists())
        || env::var_os("APPDIR")
            .is_some_and(|a| PathBuf::from(a).join("usr/lib/libvulkan.so.1").exists());
    if !loader {
        return Vulkan::Missing(
            "the Vulkan loader (libvulkan.so.1, Fedora package vulkan-loader) is not installed"
                .into(),
        );
    }
    let mut dirs: Vec<PathBuf> = vec![
        "/etc/vulkan/icd.d".into(),
        "/usr/share/vulkan/icd.d".into(),
        "/usr/local/share/vulkan/icd.d".into(),
    ];
    dirs.push(wl_core::xdg::data_home().join("vulkan/icd.d"));
    if let Some(x) = env::var_os("XDG_DATA_DIRS") {
        dirs.extend(env::split_paths(&x).map(|d| d.join("vulkan/icd.d")));
    }
    let mut drivers: Vec<String> = dirs
        .iter()
        .flat_map(|d| std::fs::read_dir(d).into_iter().flatten().flatten())
        .map(|e| e.file_name().to_string_lossy().to_string())
        .filter(|n| n.ends_with(".json"))
        .collect();
    drivers.sort();
    drivers.dedup();
    if drivers.is_empty() {
        Vulkan::Missing("no Vulkan driver (ICD) is installed (Fedora: mesa-vulkan-drivers, or your GPU vendor's driver)".into())
    } else {
        Vulkan::Available { drivers }
    }
}
