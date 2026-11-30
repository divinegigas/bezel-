//! A list of the changes an action will make, shown to the user before anything is written.
//! File edits carry their before/after text (rendered as a diff) and are applied by the plan
//! itself; other steps (unpacking, running a program) are only described here and performed by
//! the caller once the plan is accepted.

use crate::ini::diff;
use std::fmt::Write as _;
use std::fs;
use std::io;
use std::path::{Path, PathBuf};

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Change {
    /// A file whose contents change (or that is created when `before` is None).
    EditFile {
        path: PathBuf,
        before: Option<String>,
        after: String,
    },
    /// A new file or folder tree that will be created (an unpack, a copy).
    CreateTree {
        path: PathBuf,
        what: String,
        bytes: Option<u64>,
    },
    /// A program the launcher will run, with what it writes.
    Run {
        argv: Vec<String>,
        writes: Vec<String>,
    },
    /// Anything else worth telling.
    Note(String),
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Plan {
    pub title: String,
    pub changes: Vec<Change>,
}

fn human_bytes(b: u64) -> String {
    match b {
        b if b >= 1 << 30 => format!("{:.1} GB", b as f64 / (1u64 << 30) as f64),
        b if b >= 1 << 20 => format!("{:.0} MB", b as f64 / (1u64 << 20) as f64),
        b => format!("{} KB", b.div_ceil(1024)),
    }
}

/// A path for reading: the home folder shown as `~`.
pub fn tilde(p: &Path) -> String {
    match std::env::var_os("HOME").map(PathBuf::from) {
        Some(h) if h.as_os_str().len() > 1 => match p.strip_prefix(&h) {
            Ok(rest) => format!("~/{}", rest.display()),
            Err(_) => p.display().to_string(),
        },
        _ => p.display().to_string(),
    }
}

/// The same inside free text (a `writes` line).
pub fn tilde_text(t: &str) -> String {
    match std::env::var("HOME") {
        Ok(h) if h.len() > 1 => t.replace(&format!("{h}/"), "~/"),
        _ => t.to_string(),
    }
}

/// Shell-style quoting for display.
pub fn quote(arg: &str) -> String {
    if !arg.is_empty()
        && arg
            .chars()
            .all(|c| c.is_ascii_alphanumeric() || "-_./=:,+@%".contains(c))
    {
        arg.to_string()
    } else {
        format!("'{}'", arg.replace('\'', "'\\''"))
    }
}

impl Plan {
    pub fn new(title: impl Into<String>) -> Self {
        Self {
            title: title.into(),
            changes: Vec::new(),
        }
    }

    pub fn push(&mut self, c: Change) {
        self.changes.push(c);
    }

    /// Adds an edit only if the text actually changes.
    pub fn edit(&mut self, path: &Path, before: Option<String>, after: String) {
        if before.as_deref() != Some(after.as_str()) {
            self.changes.push(Change::EditFile {
                path: path.to_path_buf(),
                before,
                after,
            });
        }
    }

    pub fn is_empty(&self) -> bool {
        self.changes.iter().all(|c| matches!(c, Change::Note(_)))
    }

    pub fn render(&self) -> String {
        let mut out = format!("{}\n", self.title);
        if self.is_empty() {
            out.push_str("  (no files change)\n");
        }
        for c in &self.changes {
            match c {
                Change::EditFile {
                    path,
                    before: None,
                    after,
                } => {
                    let _ = writeln!(out, "* create {}:", tilde(path));
                    for l in after.lines() {
                        let _ = writeln!(out, "    + {l}");
                    }
                }
                Change::EditFile {
                    path,
                    before: Some(b),
                    after,
                } => {
                    let _ = writeln!(out, "* edit {} (a backup is kept as .bak):", tilde(path));
                    for l in diff(b, after).lines() {
                        let _ = writeln!(out, "    {l}");
                    }
                }
                Change::CreateTree { path, what, bytes } => {
                    let size = bytes
                        .map(|b| format!(", about {}", human_bytes(b)))
                        .unwrap_or_default();
                    let _ = writeln!(out, "* create {} ({what}{size})", tilde(path));
                }
                Change::Run { argv, writes } => {
                    let cmd: Vec<String> = argv.iter().map(|a| quote(a)).collect();
                    let _ = writeln!(out, "* run {}", cmd.join(" "));
                    for w in writes {
                        let _ = writeln!(out, "    writes {}", tilde_text(w));
                    }
                }
                Change::Note(n) => {
                    let _ = writeln!(out, "  note: {}", tilde_text(n));
                }
            }
        }
        out
    }

    /// Writes every file edit (atomically: temp file + rename; an existing file is first copied
    /// to `<name>.bak`). Other changes are the caller's.
    pub fn apply_edits(&self) -> io::Result<()> {
        for c in &self.changes {
            if let Change::EditFile {
                path,
                before,
                after,
            } = c
            {
                write_atomic(path, after.as_bytes(), before.is_some())?;
            }
        }
        Ok(())
    }
}

pub fn write_atomic(path: &Path, data: &[u8], backup: bool) -> io::Result<()> {
    if let Some(dir) = path.parent() {
        fs::create_dir_all(dir)?;
    }
    if backup && path.exists() {
        let mut bak = path.as_os_str().to_owned();
        bak.push(".bak");
        fs::copy(path, PathBuf::from(bak))?;
    }
    let mut tmp = path.as_os_str().to_owned();
    tmp.push(".tmp-wl");
    let tmp = PathBuf::from(tmp);
    fs::write(&tmp, data)?;
    fs::rename(&tmp, path)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn renders_and_applies() {
        let dir = tempfile::tempdir().unwrap();
        let f = dir.path().join("sub/settings.ini");
        let mut p = Plan::new("Test");
        assert!(p.is_empty());
        p.edit(&f, None, "a=1\n".into());
        p.push(Change::Run {
            argv: vec!["d2k".into(), "--data".into(), "/a b".into()],
            writes: vec!["x".into()],
        });
        let r = p.render();
        assert!(r.contains("* create"));
        assert!(r.contains("+ a=1"));
        assert!(r.contains("d2k --data '/a b'"));
        p.apply_edits().unwrap();
        assert_eq!(fs::read_to_string(&f).unwrap(), "a=1\n");

        let mut p = Plan::new("Edit");
        p.edit(&f, Some("a=1\n".into()), "a=1\n".into());
        assert!(p.is_empty());
        p.edit(&f, Some("a=1\n".into()), "a=2\n".into());
        assert!(p.render().contains("+ a=2"));
        p.apply_edits().unwrap();
        assert_eq!(fs::read_to_string(&f).unwrap(), "a=2\n");
        assert_eq!(
            fs::read_to_string(dir.path().join("sub/settings.ini.bak")).unwrap(),
            "a=1\n"
        );
    }
}
