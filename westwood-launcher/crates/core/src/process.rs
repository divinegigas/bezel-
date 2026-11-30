//! Running a game binary with its stdout and stderr captured into a log file and handed to the
//! caller line by line, keeping the last lines for an error report.

use std::collections::VecDeque;
use std::fs::{self, File};
use std::io::{self, BufRead, BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, ExitStatus, Stdio};
use std::sync::mpsc;
use std::thread;

#[derive(Debug)]
pub struct RunResult {
    pub status: ExitStatus,
    /// The last lines of output (both streams, in arrival order).
    pub tail: Vec<String>,
    pub log_file: Option<PathBuf>,
}

impl RunResult {
    pub fn success(&self) -> bool {
        self.status.success()
    }
}

pub const TAIL_LINES: usize = 50;

fn pump<R: Read + Send + 'static>(r: R, tx: mpsc::Sender<String>) -> thread::JoinHandle<()> {
    thread::spawn(move || {
        let mut reader = BufReader::new(r);
        let mut buf = Vec::new();
        loop {
            buf.clear();
            match reader.read_until(b'\n', &mut buf) {
                Ok(0) | Err(_) => break,
                Ok(_) => {
                    let line = String::from_utf8_lossy(&buf)
                        .trim_end_matches(['\r', '\n'])
                        .to_string();
                    if tx.send(line).is_err() {
                        break;
                    }
                }
            }
        }
    })
}

/// Runs `cmd` to completion. Every line goes to `log` (if given; the previous log is kept as
/// `<name>.prev`) and to `on_line`.
pub fn run_logged(
    mut cmd: Command,
    log: Option<&Path>,
    on_line: &mut dyn FnMut(&str),
) -> io::Result<RunResult> {
    let mut log_out = match log {
        Some(p) => {
            if let Some(dir) = p.parent() {
                fs::create_dir_all(dir)?;
            }
            if p.exists() {
                let mut prev = p.as_os_str().to_owned();
                prev.push(".prev");
                let _ = fs::rename(p, PathBuf::from(prev));
            }
            Some(File::create(p)?)
        }
        None => None,
    };
    cmd.stdin(Stdio::null())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    let mut child = cmd.spawn().map_err(|e| {
        io::Error::new(
            e.kind(),
            format!("cannot start {:?}: {e}", cmd.get_program()),
        )
    })?;
    let (tx, rx) = mpsc::channel();
    let a = pump(child.stdout.take().expect("piped"), tx.clone());
    let b = pump(child.stderr.take().expect("piped"), tx);
    let mut tail = VecDeque::with_capacity(TAIL_LINES);
    for line in rx {
        if let Some(f) = log_out.as_mut() {
            let _ = writeln!(f, "{line}");
        }
        on_line(&line);
        if tail.len() == TAIL_LINES {
            tail.pop_front();
        }
        tail.push_back(line);
    }
    let _ = a.join();
    let _ = b.join();
    let status = child.wait()?;
    Ok(RunResult {
        status,
        tail: tail.into(),
        log_file: log.map(Path::to_path_buf),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn captures_both_streams_and_status() {
        let d = tempfile::tempdir().unwrap();
        let log = d.path().join("logs/run.log");
        let mut cmd = Command::new("sh");
        cmd.args(["-c", "echo out1; echo err1 >&2; i=0; while [ $i -lt 60 ]; do echo n$i; i=$((i+1)); done; exit 3"]);
        let mut seen = 0;
        let r = run_logged(cmd, Some(&log), &mut |_| seen += 1).unwrap();
        assert_eq!(r.status.code(), Some(3));
        assert_eq!(seen, 62);
        assert_eq!(r.tail.len(), TAIL_LINES);
        assert_eq!(r.tail.last().unwrap(), "n59");
        let text = fs::read_to_string(&log).unwrap();
        assert!(text.contains("out1") && text.contains("err1"));

        let r = run_logged(Command::new("true"), Some(&log), &mut |_| {}).unwrap();
        assert!(r.success());
        assert!(d.path().join("logs/run.log.prev").exists());
    }

    #[test]
    fn missing_binary_is_an_error() {
        assert!(run_logged(Command::new("/nonexistent/d2k"), None, &mut |_| {}).is_err());
    }
}
