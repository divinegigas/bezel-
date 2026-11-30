//! Round-trip INI editing: every line of the file is kept as it was (comments, blank lines,
//! unknown keys, ordering, CRLF endings, a UTF-8 BOM); only the values of keys that are set
//! change, and new keys are appended to their section.
//!
//! Both flat files (OpenD2K's `settings.ini` is plain `key=value` lines) and `[section]` files
//! are supported. Keys before the first section header live in the "" section.

use std::fs;
use std::io;
use std::path::Path;

#[derive(Debug, Clone, PartialEq, Eq)]
enum Line {
    /// A `[name]` header (raw text kept).
    Section { name: String, raw: String },
    /// A `key=value` line (raw key text kept, so the spacing round-trips).
    Pair {
        key: String,
        raw_key: String,
        value: String,
    },
    /// Anything else: comments, blank lines, junk.
    Other(String),
}

#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct Ini {
    lines: Vec<Line>,
    bom: bool,
    crlf: bool,
    trailing_newline: bool,
}

impl Ini {
    pub fn new() -> Self {
        Self {
            trailing_newline: true,
            ..Self::default()
        }
    }

    pub fn parse(text: &str) -> Self {
        let (bom, text) = match text.strip_prefix('\u{feff}') {
            Some(rest) => (true, rest),
            None => (false, text),
        };
        let crlf = text.contains("\r\n");
        let trailing_newline = text.is_empty() || text.ends_with('\n');
        let mut lines = Vec::new();
        for raw in text.lines() {
            let raw = raw.strip_suffix('\r').unwrap_or(raw);
            let t = raw.trim();
            if t.starts_with('[') && t.ends_with(']') && t.len() >= 2 {
                lines.push(Line::Section {
                    name: t[1..t.len() - 1].trim().to_string(),
                    raw: raw.to_string(),
                });
            } else if t.starts_with('#') || t.starts_with(';') || t.is_empty() {
                lines.push(Line::Other(raw.to_string()));
            } else if let Some(eq) = raw.find('=') {
                let raw_key = raw[..eq].to_string();
                lines.push(Line::Pair {
                    key: raw_key.trim().to_string(),
                    raw_key,
                    value: raw[eq + 1..].to_string(),
                });
            } else {
                lines.push(Line::Other(raw.to_string()));
            }
        }
        Self {
            lines,
            bom,
            crlf,
            trailing_newline,
        }
    }

    /// Loads a file; a missing file is an empty document.
    pub fn load(path: &Path) -> io::Result<Self> {
        match fs::read(path) {
            Ok(bytes) => Ok(Self::parse(&String::from_utf8_lossy(&bytes))),
            Err(e) if e.kind() == io::ErrorKind::NotFound => Ok(Self::new()),
            Err(e) => Err(e),
        }
    }

    pub fn render(&self) -> String {
        let nl = if self.crlf { "\r\n" } else { "\n" };
        let mut out = String::new();
        if self.bom {
            out.push('\u{feff}');
        }
        for (i, l) in self.lines.iter().enumerate() {
            match l {
                Line::Section { raw, .. } | Line::Other(raw) => out.push_str(raw),
                Line::Pair { raw_key, value, .. } => {
                    out.push_str(raw_key);
                    out.push('=');
                    out.push_str(value);
                }
            }
            if i + 1 < self.lines.len() || self.trailing_newline {
                out.push_str(nl);
            }
        }
        out
    }

    /// Index range of a section's body (after its header, up to the next header).
    fn section_range(&self, section: &str) -> Option<(usize, usize)> {
        let start = if section.is_empty() {
            0
        } else {
            self.lines.iter().position(
                |l| matches!(l, Line::Section { name, .. } if name.eq_ignore_ascii_case(section)),
            )? + 1
        };
        let end = self.lines[start..]
            .iter()
            .position(|l| matches!(l, Line::Section { .. }))
            .map_or(self.lines.len(), |p| start + p);
        Some((start, end))
    }

    fn find(&self, section: &str, key: &str) -> Option<usize> {
        let (s, e) = self.section_range(section)?;
        // The last occurrence wins, as in OpenD2K's loader (later lines overwrite earlier ones).
        (s..e)
            .rev()
            .find(|&i| matches!(&self.lines[i], Line::Pair { key: k, .. } if k == key))
    }

    pub fn get(&self, section: &str, key: &str) -> Option<&str> {
        self.find(section, key).map(|i| match &self.lines[i] {
            Line::Pair { value, .. } => value.as_str(),
            _ => unreachable!(),
        })
    }

    /// Sets a value in place, or appends the key at the end of its section (creating the section).
    /// Returns true when the document changed.
    pub fn set(&mut self, section: &str, key: &str, value: &str) -> bool {
        if let Some(i) = self.find(section, key) {
            if let Line::Pair { value: v, .. } = &mut self.lines[i] {
                if v == value {
                    return false;
                }
                *v = value.to_string();
            }
            return true;
        }
        let pair = Line::Pair {
            key: key.to_string(),
            raw_key: key.to_string(),
            value: value.to_string(),
        };
        match self.section_range(section) {
            Some((s, e)) => {
                // After the section's last non-blank line, so a blank separator stays below it.
                let mut at = e;
                while at > s && matches!(&self.lines[at - 1], Line::Other(t) if t.trim().is_empty())
                {
                    at -= 1;
                }
                self.lines.insert(at, pair);
            }
            None => {
                self.lines.push(Line::Section {
                    name: section.to_string(),
                    raw: format!("[{section}]"),
                });
                self.lines.push(pair);
            }
        }
        true
    }

    pub fn remove(&mut self, section: &str, key: &str) -> bool {
        let mut changed = false;
        while let Some(i) = self.find(section, key) {
            self.lines.remove(i);
            changed = true;
        }
        changed
    }
}

/// A line diff of two texts for showing a pending edit (`-` removed, `+` added, two lines of
/// context). Small files only: O(n*m) LCS.
pub fn diff(old: &str, new: &str) -> String {
    let a: Vec<&str> = old.lines().collect();
    let b: Vec<&str> = new.lines().collect();
    let (n, m) = (a.len(), b.len());
    let mut lcs = vec![vec![0u32; m + 1]; n + 1];
    for i in (0..n).rev() {
        for j in (0..m).rev() {
            lcs[i][j] = if a[i] == b[j] {
                lcs[i + 1][j + 1] + 1
            } else {
                lcs[i + 1][j].max(lcs[i][j + 1])
            };
        }
    }
    let mut ops: Vec<(char, &str)> = Vec::new();
    let (mut i, mut j) = (0, 0);
    while i < n || j < m {
        if i < n && j < m && a[i] == b[j] {
            ops.push((' ', a[i]));
            i += 1;
            j += 1;
        } else if j < m && (i == n || lcs[i][j + 1] >= lcs[i + 1][j]) {
            ops.push(('+', b[j]));
            j += 1;
        } else {
            ops.push(('-', a[i]));
            i += 1;
        }
    }
    const CONTEXT: usize = 2;
    let changed: Vec<usize> = ops
        .iter()
        .enumerate()
        .filter(|(_, o)| o.0 != ' ')
        .map(|(k, _)| k)
        .collect();
    let mut out = String::new();
    let mut last_shown: Option<usize> = None;
    for (k, (tag, text)) in ops.iter().enumerate() {
        let near = changed
            .iter()
            .any(|&c| k + CONTEXT >= c && k <= c + CONTEXT);
        if !near {
            continue;
        }
        if let Some(l) = last_shown {
            if k > l + 1 {
                out.push_str("  ...\n");
            }
        }
        out.push(*tag);
        out.push(' ');
        out.push_str(text);
        out.push('\n');
        last_shown = Some(k);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn round_trips_untouched() {
        let src = "\u{feff}# comment\r\ndataDir=/x\r\nweird line\r\n\r\n[S]\r\n a = b \r\n";
        assert_eq!(Ini::parse(src).render(), src);
        let src = "k=v";
        assert_eq!(Ini::parse(src).render(), src);
    }

    #[test]
    fn set_keeps_unknown_keys_and_order() {
        let mut ini = Ini::parse("dataDir=/x\nzzz=1\nartPackUpdateCheck=1\nmore=2\n");
        assert!(ini.set("", "artPackUpdateCheck", "0"));
        assert!(!ini.set("", "artPackUpdateCheck", "0"));
        assert!(ini.set("", "newKey", "v"));
        assert_eq!(
            ini.render(),
            "dataDir=/x\nzzz=1\nartPackUpdateCheck=0\nmore=2\nnewKey=v\n"
        );
        assert_eq!(ini.get("", "zzz"), Some("1"));
    }

    #[test]
    fn sections() {
        let mut ini = Ini::parse("top=1\n\n[A]\nx=1\n\n[B]\ny=2\n");
        ini.set("A", "z", "3");
        ini.set("C", "w", "4");
        assert_eq!(
            ini.render(),
            "top=1\n\n[A]\nx=1\nz=3\n\n[B]\ny=2\n[C]\nw=4\n"
        );
        assert_eq!(ini.get("a", "z"), Some("3"));
        assert_eq!(ini.get("", "x"), None);
        assert!(ini.remove("B", "y"));
        assert_eq!(ini.get("B", "y"), None);
    }

    #[test]
    fn last_duplicate_wins() {
        let mut ini = Ini::parse("k=1\nk=2\n");
        assert_eq!(ini.get("", "k"), Some("2"));
        ini.set("", "k", "3");
        assert_eq!(ini.render(), "k=1\nk=3\n");
    }

    #[test]
    fn diff_shows_changes() {
        let d = diff("a\nb\nc\n", "a\nB\nc\nd\n");
        assert!(d.contains("- b\n"));
        assert!(d.contains("+ B\n"));
        assert!(d.contains("+ d\n"));
        assert_eq!(diff("same\n", "same\n"), "");
    }
}
