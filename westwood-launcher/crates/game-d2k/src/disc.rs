//! Just enough ISO 9660 to tell a Dune 2000 PC CD from a PlayStation disc: an image is a cooked
//! `.iso` (2048-byte sectors), a raw `.bin` (2352-byte sectors, MODE1 or MODE2/XA), or a `.cue`
//! naming such a `.bin`. Only primary-volume names are read (8.3 upper case is all we need).
//! The import itself is done by OpenD2K (`--install-from-cd`), which has its own full reader.

use std::fs::File;
use std::io::{self, Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};

const SECTOR: u64 = 2048;
const RAW: u64 = 2352;
const SYNC: [u8; 12] = [
    0, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0,
];

/// The first `FILE "name" BINARY` of a cue sheet, relative to the cue's folder.
pub fn cue_target(cue: &Path) -> io::Result<PathBuf> {
    let text = std::fs::read_to_string(cue)?;
    for line in text.lines() {
        let t = line.trim();
        if t.len() >= 5 && t[..5].eq_ignore_ascii_case("FILE ") {
            let rest = t[5..].trim();
            let name = if let Some(q) = rest.strip_prefix('"') {
                q.split('"').next().unwrap_or("")
            } else {
                rest.split_whitespace().next().unwrap_or("")
            };
            if name.is_empty() {
                break;
            }
            let p = PathBuf::from(name.replace('\\', "/"));
            let base = cue
                .parent()
                .filter(|d| !d.as_os_str().is_empty())
                .unwrap_or(Path::new("."));
            let p = if p.is_relative() { base.join(p) } else { p };
            // Cue sheets made on Windows often differ in case from the real file name.
            if !p.exists() {
                if let (Some(dir), Some(fname)) = (p.parent(), p.file_name()) {
                    if let Some(found) =
                        wl_core::fsops::find_child_nocase(dir, &fname.to_string_lossy())
                    {
                        return Ok(found);
                    }
                }
            }
            return Ok(p);
        }
    }
    Err(io::Error::new(
        io::ErrorKind::InvalidData,
        "the .cue names no image file",
    ))
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Entry {
    pub name: String,
    pub lba: u32,
    pub size: u32,
    pub dir: bool,
}

pub struct Image {
    file: File,
    /// None: cooked 2048-byte sectors; Some(offset): raw sectors with user data at offset.
    raw_offset: Option<u64>,
    pub volume_id: String,
    root: Entry,
    pub image_path: PathBuf,
}

impl Image {
    pub fn open(path: &Path) -> io::Result<Self> {
        let is_cue = path
            .extension()
            .is_some_and(|e| e.eq_ignore_ascii_case("cue"));
        let image_path = if is_cue {
            cue_target(path)?
        } else {
            path.to_path_buf()
        };
        let mut file = File::open(&image_path)?;
        let mut img = Image {
            raw_offset: None,
            volume_id: String::new(),
            root: Entry {
                name: String::new(),
                lba: 0,
                size: 0,
                dir: true,
            },
            image_path,
            file: file.try_clone()?,
        };
        // Raw? Sector 16 starts with the sync pattern, then the header's mode byte.
        let mut head = [0u8; 16];
        file.seek(SeekFrom::Start(16 * RAW))?;
        if file.read_exact(&mut head).is_ok() && head[..12] == SYNC {
            img.raw_offset = Some(if head[15] == 2 { 24 } else { 16 });
        }
        let pvd = img.read_sector(16)?;
        if pvd[0] != 1 || &pvd[1..6] != b"CD001" {
            return Err(io::Error::new(
                io::ErrorKind::InvalidData,
                "not an ISO 9660 image (no primary volume descriptor)",
            ));
        }
        img.volume_id = String::from_utf8_lossy(&pvd[40..72]).trim().to_string();
        img.root = parse_record(&pvd[156..190])
            .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidData, "bad root record"))?;
        Ok(img)
    }

    pub fn is_raw(&self) -> bool {
        self.raw_offset.is_some()
    }

    fn read_sector(&mut self, lba: u64) -> io::Result<[u8; SECTOR as usize]> {
        let pos = match self.raw_offset {
            Some(off) => lba * RAW + off,
            None => lba * SECTOR,
        };
        let mut buf = [0u8; SECTOR as usize];
        self.file.seek(SeekFrom::Start(pos))?;
        self.file.read_exact(&mut buf)?;
        Ok(buf)
    }

    pub fn list(&mut self, dir: &Entry) -> io::Result<Vec<Entry>> {
        let mut out = Vec::new();
        let sectors = (dir.size as u64).div_ceil(SECTOR).min(256); // sanity cap
        for s in 0..sectors {
            let buf = self.read_sector(dir.lba as u64 + s)?;
            let mut at = 0usize;
            while at < buf.len() {
                let len = buf[at] as usize;
                if len == 0 {
                    break; // the rest of this sector is padding
                }
                if at + len > buf.len() {
                    break;
                }
                if let Some(e) = parse_record(&buf[at..at + len]) {
                    if !e.name.is_empty() {
                        out.push(e);
                    }
                }
                at += len;
            }
        }
        Ok(out)
    }

    pub fn root_entries(&mut self) -> io::Result<Vec<Entry>> {
        let root = self.root.clone();
        self.list(&root)
    }

    /// An entry by '/'-separated path, ignoring case.
    pub fn find(&mut self, path: &str) -> io::Result<Option<Entry>> {
        let mut cur = self.root.clone();
        for part in path.split('/').filter(|p| !p.is_empty()) {
            if !cur.dir {
                return Ok(None);
            }
            match self
                .list(&cur)?
                .into_iter()
                .find(|e| e.name.eq_ignore_ascii_case(part))
            {
                Some(e) => cur = e,
                None => return Ok(None),
            }
        }
        Ok(Some(cur))
    }

    pub fn read_small_file(&mut self, e: &Entry, max: u32) -> io::Result<Vec<u8>> {
        let size = e.size.min(max) as usize;
        let mut out = Vec::with_capacity(size);
        let mut lba = e.lba as u64;
        while out.len() < size {
            let s = self.read_sector(lba)?;
            let take = (size - out.len()).min(s.len());
            out.extend_from_slice(&s[..take]);
            lba += 1;
        }
        Ok(out)
    }
}

fn parse_record(r: &[u8]) -> Option<Entry> {
    if r.len() < 34 {
        return None;
    }
    let lba = u32::from_le_bytes(r[2..6].try_into().ok()?);
    let size = u32::from_le_bytes(r[10..14].try_into().ok()?);
    let dir = r[25] & 2 != 0;
    let nlen = r[32] as usize;
    if 33 + nlen > r.len() {
        return None;
    }
    let raw = &r[33..33 + nlen];
    // "\0" = this folder, "\1" = parent.
    let name = if nlen == 1 && raw[0] <= 1 {
        String::new()
    } else {
        let s = String::from_utf8_lossy(raw).to_string();
        let s = s.split(';').next().unwrap_or("").to_string();
        s.strip_suffix('.').map(str::to_string).unwrap_or(s)
    };
    Some(Entry {
        name,
        lba,
        size,
        dir,
    })
}

#[cfg(test)]
pub(crate) mod testimg {
    //! A tiny ISO 9660 writer for tests: files in the root and one level of folders.

    use super::*;

    fn record(name: &[u8], lba: u32, size: u32, dir: bool) -> Vec<u8> {
        let mut len = 33 + name.len();
        if len % 2 == 1 {
            len += 1;
        }
        let mut r = vec![0u8; len];
        r[0] = len as u8;
        r[2..6].copy_from_slice(&lba.to_le_bytes());
        r[6..10].copy_from_slice(&lba.to_be_bytes());
        r[10..14].copy_from_slice(&size.to_le_bytes());
        r[14..18].copy_from_slice(&size.to_be_bytes());
        r[25] = if dir { 2 } else { 0 };
        r[32] = name.len() as u8;
        r[33..33 + name.len()].copy_from_slice(name);
        r
    }

    /// `files`: ("NAME.EXT" or "DIR/NAME.EXT", contents). Returns cooked 2048-byte sectors.
    pub fn build(volume: &str, files: &[(&str, &[u8])]) -> Vec<u8> {
        let mut dirs: Vec<String> = files
            .iter()
            .filter_map(|(p, _)| p.split_once('/').map(|(d, _)| d.to_string()))
            .collect();
        dirs.dedup();
        // Layout: 16 system sectors, PVD (16), terminator (17), root dir (18), subdirs (19..), files.
        let root_lba = 18u32;
        let mut next = root_lba + 1 + dirs.len() as u32;
        let mut file_lbas = Vec::new();
        for (_, data) in files {
            file_lbas.push(next);
            next += (data.len() as u32).div_ceil(2048).max(1);
        }
        let mut img = vec![0u8; next as usize * 2048];
        let dir_sector = |entries: Vec<Vec<u8>>, own: u32, parent: u32| {
            let mut s = record(&[0], own, 2048, true);
            s.extend(record(&[1], parent, 2048, true));
            for e in entries {
                s.extend(e);
            }
            s
        };
        let mut root_entries = Vec::new();
        for (i, d) in dirs.iter().enumerate() {
            root_entries.push(record(d.as_bytes(), root_lba + 1 + i as u32, 2048, true));
        }
        for (k, (p, data)) in files.iter().enumerate() {
            if !p.contains('/') {
                root_entries.push(record(
                    format!("{p};1").as_bytes(),
                    file_lbas[k],
                    data.len() as u32,
                    false,
                ));
            }
        }
        let rs = dir_sector(root_entries, root_lba, root_lba);
        img[root_lba as usize * 2048..][..rs.len()].copy_from_slice(&rs);
        for (i, d) in dirs.iter().enumerate() {
            let own = root_lba + 1 + i as u32;
            let mut es = Vec::new();
            for (k, (p, data)) in files.iter().enumerate() {
                if let Some((pd, name)) = p.split_once('/') {
                    if pd == d {
                        es.push(record(
                            format!("{name};1").as_bytes(),
                            file_lbas[k],
                            data.len() as u32,
                            false,
                        ));
                    }
                }
            }
            let s = dir_sector(es, own, root_lba);
            img[own as usize * 2048..][..s.len()].copy_from_slice(&s);
        }
        for (k, (_, data)) in files.iter().enumerate() {
            img[file_lbas[k] as usize * 2048..][..data.len()].copy_from_slice(data);
        }
        let pvd = &mut img[16 * 2048..17 * 2048];
        pvd[0] = 1;
        pvd[1..6].copy_from_slice(b"CD001");
        pvd[6] = 1;
        let mut vid = [b' '; 32];
        vid[..volume.len()].copy_from_slice(volume.as_bytes());
        pvd[40..72].copy_from_slice(&vid);
        let root = record(&[0], root_lba, 2048, true);
        pvd[156..156 + 34].copy_from_slice(&root[..34]);
        img[17 * 2048] = 255;
        img[17 * 2048 + 1..17 * 2048 + 6].copy_from_slice(b"CD001");
        img
    }

    /// Cooked sectors -> raw 2352-byte sectors (sync, header, data at 16 for MODE1 / 24 for MODE2).
    pub fn to_raw(cooked: &[u8], mode: u8) -> Vec<u8> {
        let mut out = Vec::new();
        for s in cooked.chunks(2048) {
            let mut raw = vec![0u8; 2352];
            raw[..12].copy_from_slice(&SYNC);
            raw[15] = mode;
            let off = if mode == 2 { 24 } else { 16 };
            raw[off..off + 2048].copy_from_slice(s);
            out.extend(raw);
        }
        out
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cooked_raw_and_cue() {
        let d = tempfile::tempdir().unwrap();
        let cooked = testimg::build(
            "DUNE2000",
            &[("SETUP/SETUP.Z", b"zz"), ("AUTORUN.INF", b"[autorun]")],
        );
        for (name, bytes, raw) in [
            ("a.iso", cooked.clone(), false),
            ("b.bin", testimg::to_raw(&cooked, 1), true),
            ("c.bin", testimg::to_raw(&cooked, 2), true),
        ] {
            let p = d.path().join(name);
            std::fs::write(&p, bytes).unwrap();
            let mut img = Image::open(&p).unwrap();
            assert_eq!(img.volume_id, "DUNE2000");
            assert_eq!(img.is_raw(), raw);
            let names: Vec<String> = img
                .root_entries()
                .unwrap()
                .into_iter()
                .map(|e| e.name)
                .collect();
            assert!(names.contains(&"SETUP".to_string()), "{names:?}");
            let e = img.find("setup/setup.z").unwrap().unwrap();
            assert_eq!(img.read_small_file(&e, 100).unwrap(), b"zz");
            assert!(img.find("NOPE").unwrap().is_none());
        }
        let cue = d.path().join("Game.cue");
        std::fs::write(
            &cue,
            "FILE \"B.BIN\" BINARY\n  TRACK 01 MODE1/2352\n    INDEX 01 00:00:00\n",
        )
        .unwrap();
        assert_eq!(cue_target(&cue).unwrap(), d.path().join("b.bin"));
        assert_eq!(Image::open(&cue).unwrap().volume_id, "DUNE2000");
    }

    #[test]
    fn rejects_non_iso() {
        let d = tempfile::tempdir().unwrap();
        let p = d.path().join("x.iso");
        std::fs::write(&p, vec![0u8; 40000]).unwrap();
        assert!(Image::open(&p).is_err());
    }
}
