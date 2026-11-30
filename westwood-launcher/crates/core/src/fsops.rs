//! File helpers: case-insensitive lookup (Windows-era game folders on a case-sensitive file
//! system) and copying a tree with progress into a staging folder that is renamed into place.

use std::fs;
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};

/// The entry of `dir` named `name`, ignoring ASCII case.
pub fn find_child_nocase(dir: &Path, name: &str) -> Option<PathBuf> {
    let exact = dir.join(name);
    if exact.exists() {
        return Some(exact);
    }
    fs::read_dir(dir)
        .ok()?
        .flatten()
        .find(|e| e.file_name().to_string_lossy().eq_ignore_ascii_case(name))
        .map(|e| e.path())
}

/// `rel` ("a/b/c") below `dir`, each step matched ignoring case.
pub fn find_path_nocase(dir: &Path, rel: &str) -> Option<PathBuf> {
    rel.split('/')
        .filter(|s| !s.is_empty())
        .try_fold(dir.to_path_buf(), |p, part| find_child_nocase(&p, part))
}

#[derive(Debug, Clone, Copy, Default)]
pub struct TreeSize {
    pub files: u64,
    pub bytes: u64,
}

pub fn tree_size(root: &Path) -> io::Result<TreeSize> {
    let mut t = TreeSize::default();
    walk(root, &mut |_, meta| {
        t.files += 1;
        t.bytes += meta.len();
        Ok(())
    })?;
    Ok(t)
}

fn walk(dir: &Path, f: &mut dyn FnMut(&Path, &fs::Metadata) -> io::Result<()>) -> io::Result<()> {
    for e in fs::read_dir(dir)? {
        let e = e?;
        // symlink_metadata: links are not followed (no loops, nothing outside the tree).
        let meta = e.path().symlink_metadata()?;
        if meta.is_dir() {
            walk(&e.path(), f)?;
        } else if meta.is_file() {
            f(&e.path(), &meta)?;
        }
    }
    Ok(())
}

#[derive(Debug, Clone, Default)]
pub struct CopyProgress {
    pub files_done: u64,
    pub files_total: u64,
    pub bytes_done: u64,
    pub bytes_total: u64,
    pub current: PathBuf,
}

/// Copies the tree `src` to `dest` (which must not exist): first into `<dest>.partial`, renamed
/// once complete, so an interrupted copy never looks finished. `progress` returning false cancels.
pub fn copy_tree(
    src: &Path,
    dest: &Path,
    progress: &mut dyn FnMut(&CopyProgress) -> bool,
) -> io::Result<CopyProgress> {
    if dest.exists() {
        return Err(io::Error::new(
            io::ErrorKind::AlreadyExists,
            format!("{} already exists", dest.display()),
        ));
    }
    let size = tree_size(src)?;
    let mut partial = dest.as_os_str().to_owned();
    partial.push(".partial");
    let partial = PathBuf::from(partial);
    if partial.exists() {
        fs::remove_dir_all(&partial)?;
    }
    fs::create_dir_all(&partial)?;
    let mut p = CopyProgress {
        files_total: size.files,
        bytes_total: size.bytes,
        ..Default::default()
    };
    let mut buf = vec![0u8; 1 << 20];
    let result = walk(src, &mut |file, _| {
        let rel = file.strip_prefix(src).expect("walk stays below src");
        let out = partial.join(rel);
        if let Some(parent) = out.parent() {
            fs::create_dir_all(parent)?;
        }
        p.current = rel.to_path_buf();
        let mut i = fs::File::open(file)?;
        let mut o = fs::File::create(&out)?;
        loop {
            let n = i.read(&mut buf)?;
            if n == 0 {
                break;
            }
            o.write_all(&buf[..n])?;
            p.bytes_done += n as u64;
            if !progress(&p) {
                return Err(io::Error::new(io::ErrorKind::Interrupted, "cancelled"));
            }
        }
        p.files_done += 1;
        Ok(())
    });
    if let Err(e) = result {
        let _ = fs::remove_dir_all(&partial);
        return Err(e);
    }
    progress(&p);
    fs::rename(&partial, dest)?;
    Ok(p)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn nocase_and_copy() {
        let d = tempfile::tempdir().unwrap();
        let src = d.path().join("src");
        fs::create_dir_all(src.join("DATA/Bin")).unwrap();
        fs::write(src.join("DATA/Bin/VARS.BIN"), b"12345").unwrap();
        fs::write(src.join("top.txt"), b"x").unwrap();
        assert_eq!(
            find_path_nocase(&src, "data/bin/vars.bin").unwrap(),
            src.join("DATA/Bin/VARS.BIN")
        );
        assert!(find_path_nocase(&src, "data/nope").is_none());

        let dest = d.path().join("out/copy");
        fs::create_dir_all(dest.parent().unwrap()).unwrap();
        let mut calls = 0;
        let p = copy_tree(&src, &dest, &mut |_| {
            calls += 1;
            true
        })
        .unwrap();
        assert_eq!((p.files_done, p.bytes_done), (2, 6));
        assert!(calls > 0);
        assert_eq!(fs::read(dest.join("DATA/Bin/VARS.BIN")).unwrap(), b"12345");
        assert!(copy_tree(&src, &dest, &mut |_| true).is_err());

        let dest2 = d.path().join("out/cancelled");
        assert!(copy_tree(&src, &dest2, &mut |_| false).is_err());
        assert!(!dest2.exists());
        assert!(!d.path().join("out/cancelled.partial").exists());
    }
}
