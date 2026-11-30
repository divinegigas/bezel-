//! Long work (unpacking, copying, running the game) on a worker thread, reported to the UI
//! through a channel. Each message wakes the UI.

use eframe::egui;
use game_d2k::import;
use std::path::PathBuf;
use std::sync::mpsc::{self, Receiver};
use std::thread;

pub enum Msg {
    Progress(f32, String),
    Line(String),
    Finished(Result<Outcome, String>),
}

#[derive(Debug)]
pub enum Outcome {
    Import(import::Done),
    ArtPack(PathBuf),
    /// The update check: a newer launcher (if any) and OpenD2K's newest version (if known).
    UpdateCheck {
        launcher: Option<wl_core::update::Release>,
        game_latest: Option<String>,
    },
    /// Added to Steam for this many accounts; whether Steam was restarted.
    Steam(usize, bool),
    /// The AppImage was replaced by this version.
    Updated(String),
    /// How many packs were installed from the offline archive.
    Archive(usize),
    Game {
        ok: bool,
        status: String,
        tail: Vec<String>,
        log: PathBuf,
    },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Kind {
    Import,
    ArtPack,
    Game,
    Update,
    Steam,
}

pub struct Job {
    pub kind: Kind,
    pub title: String,
    pub progress: Option<(f32, String)>,
    rx: Receiver<Msg>,
}

/// The sending side handed to the work: every message wakes the UI.
pub struct Reporter {
    tx: mpsc::Sender<Msg>,
    ctx: egui::Context,
}

impl Reporter {
    pub fn send(&self, m: Msg) {
        let _ = self.tx.send(m);
        self.ctx.request_repaint();
    }
}

impl Job {
    pub fn spawn(
        ctx: &egui::Context,
        kind: Kind,
        title: impl Into<String>,
        work: impl FnOnce(&Reporter) -> Result<Outcome, String> + Send + 'static,
    ) -> Job {
        let (tx, rx) = mpsc::channel();
        let rep = Reporter {
            tx,
            ctx: ctx.clone(),
        };
        thread::spawn(move || {
            let r = work(&rep);
            rep.send(Msg::Finished(r));
        });
        Job {
            kind,
            title: title.into(),
            progress: None,
            rx,
        }
    }

    /// Messages that arrived since the last frame.
    pub fn drain(&mut self) -> Vec<Msg> {
        let msgs: Vec<Msg> = self.rx.try_iter().collect();
        for m in &msgs {
            if let Msg::Progress(f, t) = m {
                self.progress = Some((*f, t.clone()));
            }
        }
        msgs
    }
}
