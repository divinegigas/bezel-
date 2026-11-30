//! Adding a game to the Steam library as a non-Steam shortcut, with library art.
//!
//! Steam keeps non-Steam games in `userdata/<account>/config/shortcuts.vdf` (binary KeyValues)
//! and custom art in `userdata/<account>/config/grid/<appid>{p,,_hero,_logo,_icon}.png`. The
//! shortcut's app id is `crc32(exe + name) | 0x80000000`, written into the file so the art
//! names match. Steam rewrites shortcuts.vdf from memory when it exits, so it must not be
//! running while the file is changed; [`shutdown`] closes it.
//!
//! Every existing shortcut is kept: the file is parsed into a tree and written back whole.

use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::time::{Duration, Instant};

// ---- binary KeyValues ---------------------------------------------------------------------

#[derive(Debug, Clone, PartialEq)]
pub enum Value {
    Map(Vec<(String, Value)>),
    Str(String),
    Int(i32),
    Float(f32),
    Ptr(i32),
    U64(u64),
}

impl Value {
    pub fn get(&self, key: &str) -> Option<&Value> {
        match self {
            Value::Map(m) => m
                .iter()
                .find(|(k, _)| k.eq_ignore_ascii_case(key))
                .map(|(_, v)| v),
            _ => None,
        }
    }
    pub fn str(&self, key: &str) -> Option<&str> {
        match self.get(key) {
            Some(Value::Str(s)) => Some(s),
            _ => None,
        }
    }
}

struct Reader<'a> {
    b: &'a [u8],
    at: usize,
}

impl Reader<'_> {
    fn byte(&mut self) -> Result<u8, String> {
        let v = *self.b.get(self.at).ok_or("shortcuts.vdf ends early")?;
        self.at += 1;
        Ok(v)
    }
    fn cstr(&mut self) -> Result<String, String> {
        let end = self.b[self.at..]
            .iter()
            .position(|&c| c == 0)
            .ok_or("unterminated string in shortcuts.vdf")?;
        let s = String::from_utf8_lossy(&self.b[self.at..self.at + end]).into_owned();
        self.at += end + 1;
        Ok(s)
    }
    fn bytes<const N: usize>(&mut self) -> Result<[u8; N], String> {
        let s = self
            .b
            .get(self.at..self.at + N)
            .ok_or("shortcuts.vdf ends early")?;
        self.at += N;
        Ok(s.try_into().unwrap())
    }
    fn map(&mut self) -> Result<Vec<(String, Value)>, String> {
        let mut m = Vec::new();
        loop {
            let t = self.byte()?;
            if t == 0x08 {
                return Ok(m);
            }
            let k = self.cstr()?;
            let v = match t {
                0x00 => Value::Map(self.map()?),
                0x01 => Value::Str(self.cstr()?),
                0x02 => Value::Int(i32::from_le_bytes(self.bytes()?)),
                0x03 => Value::Float(f32::from_le_bytes(self.bytes()?)),
                0x04 => Value::Ptr(i32::from_le_bytes(self.bytes()?)),
                0x07 => Value::U64(u64::from_le_bytes(self.bytes()?)),
                other => return Err(format!("unknown value type {other:#x} in shortcuts.vdf")),
            };
            m.push((k, v));
        }
    }
}

/// Parses a whole binary KeyValues file (one or more top-level entries) as a map.
pub fn parse(b: &[u8]) -> Result<Value, String> {
    let mut r = Reader { b, at: 0 };
    let mut top = Vec::new();
    while r.at < b.len() {
        let t = r.byte()?;
        if t == 0x08 {
            break; // the file's final terminator
        }
        if t != 0x00 {
            return Err("shortcuts.vdf does not start with a map".into());
        }
        let k = r.cstr()?;
        top.push((k, Value::Map(r.map()?)));
    }
    Ok(Value::Map(top))
}

fn write_map(out: &mut Vec<u8>, m: &[(String, Value)]) {
    for (k, v) in m {
        let (t, body): (u8, Vec<u8>) = match v {
            Value::Map(_) => (0x00, Vec::new()),
            Value::Str(s) => (0x01, [s.as_bytes(), &[0]].concat()),
            Value::Int(i) => (0x02, i.to_le_bytes().to_vec()),
            Value::Float(f) => (0x03, f.to_le_bytes().to_vec()),
            Value::Ptr(i) => (0x04, i.to_le_bytes().to_vec()),
            Value::U64(u) => (0x07, u.to_le_bytes().to_vec()),
        };
        out.push(t);
        out.extend_from_slice(k.as_bytes());
        out.push(0);
        match v {
            Value::Map(inner) => {
                write_map(out, inner);
                out.push(0x08);
            }
            _ => out.extend(body),
        }
    }
}

pub fn serialize(v: &Value) -> Vec<u8> {
    let mut out = Vec::new();
    if let Value::Map(m) = v {
        write_map(&mut out, m);
    }
    out.push(0x08);
    out
}

// ---- shortcuts ----------------------------------------------------------------------------

fn crc32(data: &[u8]) -> u32 {
    let mut crc = !0u32;
    for &b in data {
        crc ^= b as u32;
        for _ in 0..8 {
            crc = if crc & 1 != 0 {
                (crc >> 1) ^ 0xEDB8_8320
            } else {
                crc >> 1
            };
        }
    }
    !crc
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Shortcut {
    pub name: String,
    pub exe: PathBuf,
    pub start_dir: PathBuf,
    pub launch_options: String,
    pub icon: PathBuf,
}

impl Shortcut {
    fn exe_field(&self) -> String {
        format!("\"{}\"", self.exe.display())
    }
    /// The 32-bit app id Steam uses for this shortcut's art (`<appid>p.png`, ...).
    pub fn app_id(&self) -> u32 {
        crc32(format!("{}{}", self.exe_field(), self.name).as_bytes()) | 0x8000_0000
    }
    fn entry(&self) -> Value {
        let s = |k: &str, v: String| (k.to_string(), Value::Str(v));
        let i = |k: &str, v: i32| (k.to_string(), Value::Int(v));
        Value::Map(vec![
            i("appid", self.app_id() as i32),
            s("AppName", self.name.clone()),
            s("Exe", self.exe_field()),
            s("StartDir", format!("\"{}\"", self.start_dir.display())),
            s("icon", self.icon.display().to_string()),
            s("ShortcutPath", String::new()),
            s("LaunchOptions", self.launch_options.clone()),
            i("IsHidden", 0),
            i("AllowDesktopConfig", 1),
            i("AllowOverlay", 1),
            i("openvr", 0),
            i("Devkit", 0),
            s("DevkitGameID", String::new()),
            i("DevkitOverrideAppID", 0),
            i("LastPlayTime", 0),
            s("FlatpakAppID", String::new()),
            ("tags".into(), Value::Map(Vec::new())),
        ])
    }
}

/// Adds `sc` to a shortcuts.vdf tree, replacing an earlier copy (same AppName, or same Exe).
/// Returns true when one was replaced.
pub fn upsert(doc: &mut Value, sc: &Shortcut) -> bool {
    let Value::Map(top) = doc else { unreachable!() };
    if !top.iter().any(|(k, _)| k.eq_ignore_ascii_case("shortcuts")) {
        top.push(("shortcuts".into(), Value::Map(Vec::new())));
    }
    let Some((_, Value::Map(list))) = top
        .iter_mut()
        .find(|(k, _)| k.eq_ignore_ascii_case("shortcuts"))
    else {
        unreachable!()
    };
    let exe = sc.exe_field();
    if let Some(slot) = list.iter_mut().find(|(_, v)| {
        v.str("AppName") == Some(sc.name.as_str()) || v.str("Exe") == Some(exe.as_str())
    }) {
        slot.1 = sc.entry();
        return true;
    }
    let next = list
        .iter()
        .filter_map(|(k, _)| k.parse::<u32>().ok())
        .max()
        .map_or(0, |n| n + 1);
    list.push((next.to_string(), sc.entry()));
    false
}

// ---- finding Steam ------------------------------------------------------------------------

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Install {
    pub root: PathBuf,
    pub flatpak: bool,
    /// `userdata/<account>` folders of the accounts that have logged in here.
    pub users: Vec<PathBuf>,
}

pub fn find() -> Vec<Install> {
    let Some(home) = std::env::var_os("HOME").map(PathBuf::from) else {
        return Vec::new();
    };
    let mut out: Vec<Install> = Vec::new();
    for (p, flatpak) in [
        (home.join(".local/share/Steam"), false),
        (home.join(".steam/steam"), false),
        (home.join(".steam/root"), false),
        (
            home.join(".var/app/com.valvesoftware.Steam/.local/share/Steam"),
            true,
        ),
    ] {
        let Ok(root) = fs::canonicalize(&p) else {
            continue;
        };
        if out.iter().any(|i| i.root == root) {
            continue;
        }
        let mut users: Vec<PathBuf> = fs::read_dir(root.join("userdata"))
            .into_iter()
            .flatten()
            .flatten()
            .filter(|e| {
                let n = e.file_name().to_string_lossy().to_string();
                n != "0" && n.chars().all(|c| c.is_ascii_digit()) && e.path().is_dir()
            })
            .map(|e| e.path())
            .collect();
        users.sort();
        if !users.is_empty() {
            out.push(Install {
                root,
                flatpak,
                users,
            });
        }
    }
    out
}

/// Whether a Steam client is running (a live process named `steam`; finished ones that are
/// still listed, "zombies", do not count).
pub fn running() -> bool {
    fs::read_dir("/proc")
        .into_iter()
        .flatten()
        .flatten()
        .any(|e| {
            e.file_name()
                .to_string_lossy()
                .chars()
                .all(|c| c.is_ascii_digit())
                && fs::read_to_string(e.path().join("comm")).is_ok_and(|c| c.trim() == "steam")
                && fs::read_to_string(e.path().join("stat")).is_ok_and(|st| {
                    st.rsplit_once(')')
                        .is_some_and(|(_, rest)| !rest.trim_start().starts_with(['Z', 'X']))
                })
        })
}

/// Collects a child process once it ends, so it does not linger as a zombie.
fn reap(mut child: std::process::Child) {
    std::thread::spawn(move || {
        let _ = child.wait();
    });
}

fn steam_cmd(flatpak: bool) -> Command {
    if flatpak {
        let mut c = Command::new("flatpak");
        c.args(["run", "com.valvesoftware.Steam"]);
        c
    } else {
        Command::new("steam")
    }
}

/// Asks Steam to exit and waits (up to `timeout`) until it has.
pub fn shutdown(flatpak: bool, timeout: Duration) -> Result<(), String> {
    let child = steam_cmd(flatpak)
        .arg("-shutdown")
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .map_err(|e| format!("cannot ask Steam to close: {e}"))?;
    reap(child);
    let t0 = Instant::now();
    while running() {
        if t0.elapsed() > timeout {
            return Err("Steam did not close; close it (Steam menu → Exit) and try again".into());
        }
        std::thread::sleep(Duration::from_millis(500));
    }
    std::thread::sleep(Duration::from_secs(1)); // let it finish writing its files
    Ok(())
}

/// Starts Steam in the background (it outlives the launcher).
pub fn start(flatpak: bool) -> Result<(), String> {
    steam_cmd(flatpak)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .spawn()
        .map(reap)
        .map_err(|e| format!("cannot start Steam: {e}"))
}

/// The art for a shortcut: (file suffix after the app id, PNG bytes). Suffixes: "p" (library
/// capsule 600x900), "" (wide 920x430), "_hero" (1920x620), "_logo", "_icon".
pub type Art<'a> = [(&'a str, &'a [u8])];

/// The files that adding would write for one account.
pub fn files_for(user: &Path, sc: &Shortcut, art: &Art) -> Vec<PathBuf> {
    let cfg = user.join("config");
    let mut v = vec![cfg.join("shortcuts.vdf")];
    v.extend(art.iter().map(|(suffix, _)| {
        cfg.join("grid")
            .join(format!("{}{suffix}.png", sc.app_id()))
    }));
    v
}

/// Writes the shortcut and its art for one account (Steam must not be running). A previous
/// shortcuts.vdf is kept as shortcuts.vdf.bak. Returns true when an earlier entry was updated.
pub fn add(user: &Path, sc: &Shortcut, art: &Art) -> Result<bool, String> {
    let cfg = user.join("config");
    let file = cfg.join("shortcuts.vdf");
    let mut doc = match fs::read(&file) {
        Ok(b) if !b.is_empty() => parse(&b)?,
        Ok(_) => Value::Map(Vec::new()),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Value::Map(Vec::new()),
        Err(e) => return Err(format!("cannot read {}: {e}", file.display())),
    };
    let replaced = upsert(&mut doc, sc);
    let grid = cfg.join("grid");
    fs::create_dir_all(&grid).map_err(|e| format!("cannot create {}: {e}", grid.display()))?;
    for (suffix, png) in art {
        let p = grid.join(format!("{}{suffix}.png", sc.app_id()));
        fs::write(&p, png).map_err(|e| format!("cannot write {}: {e}", p.display()))?;
    }
    crate::plan::write_atomic(&file, &serialize(&doc), file.exists())
        .map_err(|e| format!("cannot write {}: {e}", file.display()))?;
    Ok(replaced)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sc() -> Shortcut {
        Shortcut {
            name: "Dune 2000".into(),
            exe: "/home/u/Games/OpenD2K-Launcher.AppImage".into(),
            start_dir: "/home/u/Games".into(),
            launch_options: "--play".into(),
            icon: "/x/icon.png".into(),
        }
    }

    #[test]
    fn crc_and_appid() {
        assert_eq!(crc32(b"123456789"), 0xCBF4_3926);
        assert!(sc().app_id() & 0x8000_0000 != 0);
    }

    #[test]
    fn keeps_other_shortcuts_and_replaces_ours() {
        // An existing file with one shortcut (and a type Steam writes but we never touch).
        let mut other = Value::Map(Vec::new());
        upsert(
            &mut other,
            &Shortcut {
                name: "Other Game".into(),
                exe: "/bin/other".into(),
                ..sc()
            },
        );
        if let Value::Map(top) = &mut other {
            if let Some((_, Value::Map(list))) = top.first_mut() {
                if let Some((_, Value::Map(e))) = list.first_mut() {
                    e.push(("LastPlayTime64".into(), Value::U64(1 << 40)));
                }
            }
        }
        let bytes = serialize(&other);
        let mut doc = parse(&bytes).unwrap();
        assert_eq!(serialize(&doc), bytes, "round trip is exact");

        assert!(!upsert(&mut doc, &sc()));
        assert!(upsert(
            &mut doc,
            &Shortcut {
                launch_options: "--play -x".into(),
                ..sc()
            }
        ));
        let back = parse(&serialize(&doc)).unwrap();
        let list = back.get("shortcuts").unwrap();
        let Value::Map(items) = list else { panic!() };
        assert_eq!(items.len(), 2);
        assert_eq!(items[0].0, "0");
        assert_eq!(items[1].0, "1");
        assert_eq!(items[0].1.str("AppName"), Some("Other Game"));
        assert_eq!(items[1].1.str("LaunchOptions"), Some("--play -x"));
        assert_eq!(
            items[1].1.get("appid"),
            Some(&Value::Int(sc().app_id() as i32))
        );
    }

    #[test]
    fn add_writes_files() {
        let d = tempfile::tempdir().unwrap();
        let user = d.path().join("userdata/12345");
        fs::create_dir_all(user.join("config")).unwrap();
        let art: &Art = &[("p", b"P"), ("_hero", b"H")];
        assert!(!add(&user, &sc(), art).unwrap());
        assert!(add(&user, &sc(), art).unwrap(), "second time updates");
        let id = sc().app_id();
        assert_eq!(
            fs::read(user.join(format!("config/grid/{id}p.png"))).unwrap(),
            b"P"
        );
        assert!(user.join("config/shortcuts.vdf.bak").exists());
        let doc = parse(&fs::read(user.join("config/shortcuts.vdf")).unwrap()).unwrap();
        let Some(Value::Map(items)) = doc.get("shortcuts") else {
            panic!()
        };
        assert_eq!(items.len(), 1);
        assert_eq!(files_for(&user, &sc(), art).len(), 3);
    }

    #[test]
    fn rejects_garbage() {
        assert!(parse(b"\x05junk").is_err());
        assert!(parse(b"\x00shortcuts\x00\x01AppName\x00abc").is_err());
    }
}
