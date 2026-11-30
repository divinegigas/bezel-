//! The OpenD2K window: a first-run wizard (game data → cutscenes → art pack → graphics), then
//! the main window. Anything that writes into OpenD2K's folder is shown as a plan in a dialog
//! first and only done after "Apply".

use crate::jobs::{Job, Kind, Msg, Outcome};
use crate::theme;
use eframe::egui::{self, Color32, RichText};
use egui_file_dialog::FileDialog;
use game_d2k::archive::{self, Archive};
use game_d2k::artpack::{self, ZipPlan};
use game_d2k::config::{Config, FolderMode};
use game_d2k::download;
use game_d2k::import::{self, Action, ImportPlan};
use game_d2k::launch::{self, Problem};
use game_d2k::paths::{self, Layout};
use game_d2k::settings::{self, Preset};
use game_d2k::source::{self, Source};
use game_d2k::system::{self, Vulkan};
use std::collections::VecDeque;
use std::path::{Path, PathBuf};
use std::process::Command;
use wl_core::plan::{tilde, tilde_text};
use wl_core::update;
use wl_core::{Change, Ini, Plan};

const LOG_LINES: usize = 400;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Step {
    Data,
    Cutscenes,
    ArtPack,
    Graphics,
}

impl Step {
    const ALL: [Step; 4] = [Step::Data, Step::Cutscenes, Step::ArtPack, Step::Graphics];
    fn title(self) -> &'static str {
        match self {
            Step::Data => "Game data",
            Step::Cutscenes => "Cutscenes",
            Step::ArtPack => "Art pack",
            Step::Graphics => "Graphics",
        }
    }
    fn next(self) -> Option<Step> {
        Step::ALL
            .iter()
            .position(|s| *s == self)
            .and_then(|i| Step::ALL.get(i + 1).copied())
    }
    fn prev(self) -> Option<Step> {
        Step::ALL
            .iter()
            .position(|s| *s == self)
            .and_then(|i| i.checked_sub(1))
            .map(|i| Step::ALL[i])
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Page {
    Wizard(Step),
    Main,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum PickFor {
    DataFile,
    DataFolder,
    CutsceneFile,
    ArtPackZip,
    Binary,
}

enum Pending {
    Import(Box<ImportPlan>),
    ArtPack(ZipPlan),
    Archive(Vec<String>),
    Download3d,
    Steam,
    Offline,
    OfflineThenPlay,
}

enum Modal {
    Update {
        rel: update::Release,
        game_note: Option<String>,
    },
    Restart {
        version: String,
    },
    Confirm {
        plan: Plan,
        then: Pending,
    },
    Info {
        title: String,
        body: String,
    },
    GameFailed {
        status: String,
        tail: Vec<String>,
        log: PathBuf,
    },
    Vulkan3d {
        why: String,
    },
}

pub struct App {
    cfg: Config,
    cfg_ini: Ini,
    cfg_file: PathBuf,
    layout: Layout,
    pub page: Page,
    picker: FileDialog,
    pick_for: Option<PickFor>,
    modal: Option<Modal>,
    job: Option<Job>,
    log: VecDeque<String>,
    /// The last result shown under the buttons: (ok, text).
    notice: Option<(bool, String)>,
    vulkan: Vulkan,
    binary_text: String,
    user_dir_text: String,
    archive: Option<Archive>,
    icon: Option<egui::TextureHandle>,
    archive_text: String,
    /// A file given on the command line or dropped on the window, handled on the next frame.
    pending_open: Option<PathBuf>,
}

/// The Steam shortcut for this AppImage.
fn steam_shortcut(app: &Path) -> wl_core::steam::Shortcut {
    wl_core::steam::Shortcut {
        name: STEAM_NAME.into(),
        exe: app.to_path_buf(),
        start_dir: app.parent().map(Path::to_path_buf).unwrap_or_default(),
        launch_options: "--play".into(),
        icon: PathBuf::new(),
    }
}

/// The archive is the copy inside the running AppImage.
fn bundled(a: &Archive) -> bool {
    std::env::var_os("APPDIR").is_some_and(|d| a.dir.starts_with(d))
}

/// The 3D packs of the archive that are not installed (or are older).
fn missing_3d(a: &Archive, layout: &Layout) -> Vec<String> {
    a.items
        .iter()
        .filter(|i| i.for3d && i.present() && !i.up_to_date(layout))
        .map(|i| i.name.clone())
        .collect()
}

/// A one-line value that is cut short to fit; the full text on hover.
fn value(ui: &mut egui::Ui, text: &str, color: Option<Color32>) {
    let mut t = RichText::new(text);
    if let Some(c) = color {
        t = t.color(c);
    }
    ui.add(egui::Label::new(t).truncate()).on_hover_text(text);
}

const FILTER_SOURCES: &str = "Disc images and installers";
const FILTER_ZIP: &str = "Art pack (.zip)";

/// A filter on file extensions, ignoring case (old CDs have upper-case names).
fn ext_filter(exts: &'static [&'static str]) -> egui_file_dialog::Filter<Path> {
    egui_file_dialog::Filter::new(move |p: &Path| {
        p.extension()
            .and_then(|e| e.to_str())
            .is_some_and(|e| exts.iter().any(|x| x.eq_ignore_ascii_case(e)))
    })
}

fn make_picker() -> FileDialog {
    let mut d = FileDialog::new()
        .default_size([760.0, 480.0])
        .add_file_filter(
            FILTER_SOURCES,
            ext_filter(&["cue", "bin", "iso", "img", "exe"]),
        )
        .add_file_filter(FILTER_ZIP, ext_filter(&["zip"]));
    if let Some(home) = std::env::var_os("HOME") {
        d = d.initial_directory(PathBuf::from(home));
    }
    d.config_mut().opening_mode = egui_file_dialog::OpeningMode::LastPickedDir;
    d
}

fn ok_color(_ui: &egui::Ui) -> Color32 {
    theme::OK
}

/// The library art for "Add to Steam" (packaging/make-steam-art.py).
const STEAM_ART: &[(&str, &[u8])] = &[
    ("p", include_bytes!("../assets/steam/capsule.png")),
    ("", include_bytes!("../assets/steam/wide.png")),
    ("_hero", include_bytes!("../assets/steam/hero.png")),
    ("_logo", include_bytes!("../assets/steam/logo.png")),
    ("_icon", include_bytes!("../assets/steam/icon.png")),
];
pub const STEAM_NAME: &str = "Dune 2000";

pub enum QuickPlay {
    /// The game ran; exit with this code.
    Exited(i32),
    /// Setup is not complete: open the window.
    NeedWindow,
    /// The game failed: open the window showing why.
    Failed {
        status: String,
        tail: Vec<String>,
        log: PathBuf,
    },
}

/// `--play` (the Steam shortcut): start the game straight away when everything is set up,
/// and wait for it (so Steam sees it running). Anything missing opens the window instead.
pub fn quick_play() -> QuickPlay {
    let Ok((cfg, _)) = Config::load(&paths::launcher_config_file()) else {
        return QuickPlay::NeedWindow;
    };
    let layout = Layout::new(cfg.user_dir.as_deref());
    let Some(d2k) = system::find_binary(cfg.binary.as_deref()) else {
        return QuickPlay::NeedWindow;
    };
    if !(cfg.setup_done || cfg.data_dir.is_some())
        || !settings::is_offline(&layout.settings_ini())
        || launch::check(&cfg, &layout).iter().any(|p| p.blocking())
    {
        return QuickPlay::NeedWindow;
    }
    let log = paths::launcher_log_dir().join("opend2k.log");
    let cmd = launch::command(&d2k, &launch::args(&cfg, &layout, &[]));
    match wl_core::process::run_logged(cmd, Some(&log), &mut |_| {}) {
        Ok(r) if r.success() => QuickPlay::Exited(0),
        Ok(r) => QuickPlay::Failed {
            status: r.status.to_string(),
            tail: r.tail,
            log,
        },
        Err(e) => QuickPlay::Failed {
            status: "an error".into(),
            tail: vec![e.to_string()],
            log,
        },
    }
}

impl App {
    /// Opens the window on the "game failed" report (after a `--play` start).
    pub fn show_game_failed(&mut self, status: String, tail: Vec<String>, log: PathBuf) {
        self.modal = Some(Modal::GameFailed { status, tail, log });
    }

    fn add_to_steam(&mut self) {
        let Some(app) = update::running_appimage() else {
            return self.info(
                "Add to Steam",
                "This works from the AppImage: Steam needs a fixed program to start.",
            );
        };
        let installs = wl_core::steam::find();
        if installs.is_empty() {
            return self.info(
                "Steam not found",
                "No Steam account was found (~/.local/share/Steam/userdata). Start Steam and log in once, then try again.",
            );
        }
        let sc = steam_shortcut(&app);
        let mut plan = Plan::new(format!("Add \"{STEAM_NAME}\" to your Steam library"));
        plan.push(Change::Note(format!(
            "Steam will start: {} --play (straight into the game)",
            app.display()
        )));
        for inst in &installs {
            for user in &inst.users {
                for f in wl_core::steam::files_for(user, &sc, STEAM_ART) {
                    let what = if f.extension().is_some_and(|e| e == "vdf") {
                        "Steam's list of non-Steam games: the others are kept; backup as shortcuts.vdf.bak"
                    } else {
                        "library art"
                    };
                    plan.push(Change::CreateTree {
                        path: f,
                        what: what.into(),
                        bytes: None,
                    });
                }
            }
            if inst.flatpak {
                plan.push(Change::Note(
                    "this is the Flatpak Steam: it may not be allowed to start programs outside its sandbox".into(),
                ));
            }
        }
        if wl_core::steam::running() {
            plan.push(Change::Note("Steam is running: it is closed first (it rewrites that list when it exits) and started again afterwards".into()));
        }
        plan.push(Change::Note(
            "if you move the AppImage, press Add to Steam again".into(),
        ));
        self.modal = Some(Modal::Confirm {
            plan,
            then: Pending::Steam,
        });
    }

    pub fn new(open: Option<PathBuf>) -> Self {
        let cfg_file = paths::launcher_config_file();
        let (cfg, cfg_ini, notice) = match Config::load(&cfg_file) {
            Ok((c, i)) => (c, i, None),
            Err(e) => (
                Config::default(),
                Ini::new(),
                Some((false, format!("cannot read {}: {e}", cfg_file.display()))),
            ),
        };
        let layout = Layout::new(cfg.user_dir.as_deref());
        let page = if cfg.setup_done || cfg.data_dir.is_some() {
            Page::Main
        } else {
            Page::Wizard(Step::Data)
        };
        let cfg_archive = cfg.archive_dir.clone();
        let binary_text = cfg
            .binary
            .as_ref()
            .map(|p| p.display().to_string())
            .unwrap_or_default();
        let user_dir_text = cfg
            .user_dir
            .as_ref()
            .map(|p| p.display().to_string())
            .unwrap_or_default();
        App {
            cfg,
            cfg_ini,
            cfg_file,
            layout,
            page,
            picker: make_picker(),
            pick_for: None,
            modal: None,
            job: None,
            log: VecDeque::new(),
            notice,
            vulkan: system::vulkan(),
            binary_text,
            user_dir_text,
            archive: archive::find(cfg_archive.as_deref()),
            archive_text: cfg_archive
                .as_ref()
                .map(|p| p.display().to_string())
                .unwrap_or_default(),
            pending_open: open,
            icon: None,
        }
    }

    fn save_cfg(&mut self) {
        if let Err(e) = self.cfg.save(&self.cfg_file, self.cfg_ini.clone()) {
            self.notice = Some((
                false,
                format!("cannot save {}: {e}", self.cfg_file.display()),
            ));
        }
        // Keep the round-trip document in step with what is on disk.
        if let Ok((_, ini)) = Config::load(&self.cfg_file) {
            self.cfg_ini = ini;
        }
    }

    fn d2k(&self) -> Option<PathBuf> {
        system::find_binary(self.cfg.binary.as_deref())
    }

    fn busy(&self) -> bool {
        self.job.is_some()
    }

    fn push_log(&mut self, line: String) {
        if self.log.len() == LOG_LINES {
            self.log.pop_front();
        }
        self.log.push_back(line);
    }

    fn info(&mut self, title: &str, body: impl Into<String>) {
        self.modal = Some(Modal::Info {
            title: title.into(),
            body: body.into(),
        });
    }

    fn open_picker(&mut self, what: PickFor) {
        self.pick_for = Some(what);
        self.picker.config_mut().default_file_filter = match what {
            PickFor::DataFile | PickFor::CutsceneFile => Some(FILTER_SOURCES.into()),
            PickFor::ArtPackZip => Some(FILTER_ZIP.into()),
            PickFor::DataFolder | PickFor::Binary => None,
        };
        match what {
            PickFor::DataFolder => self.picker.pick_directory(),
            _ => self.picker.pick_file(),
        }
    }

    // ---- actions -------------------------------------------------------------------------

    fn source_picked(&mut self, path: &Path) {
        let path = std::path::absolute(path).unwrap_or_else(|_| path.to_path_buf());
        let src = match source::classify(&path) {
            Ok(s) => s,
            Err(e) => return self.info("Not something I can import", e),
        };
        let d2k = self.d2k();
        let ip = match import::plan_import(
            &src,
            &self.layout,
            &self.cfg,
            d2k.as_deref().unwrap_or(Path::new("d2k")),
        ) {
            Ok(ip) => ip,
            Err(e) => return self.info("Cannot plan the import", e.to_string()),
        };
        if matches!(ip.action, Action::RunD2k { .. }) && d2k.is_none() {
            return self.info(
                "OpenD2K not found",
                "The d2k program was not found. Set its path under Advanced on the main window (or $OPEND2K_BIN).",
            );
        }
        if matches!(src, Source::Ps1Disc { .. }) && self.page == Page::Wizard(Step::Data) {
            self.notice = Some((
                true,
                "That is the PlayStation disc: it is kept for the cutscenes. The game data still has to come \
                 from the PC CD, an installed game or the Gruntmods installer."
                    .into(),
            ));
        }
        self.modal = Some(Modal::Confirm {
            plan: ip.plan.clone(),
            then: Pending::Import(Box::new(ip)),
        });
    }

    /// A file from outside the picker: a .zip is an art pack, anything else a game source.
    fn open_path(&mut self, path: &Path) {
        if self.busy() || self.modal.is_some() {
            return;
        }
        if path
            .extension()
            .is_some_and(|e| e.eq_ignore_ascii_case("zip"))
        {
            self.artpack_picked(path);
        } else {
            self.source_picked(path);
        }
    }

    fn artpack_picked(&mut self, path: &Path) {
        match artpack::inspect_zip(path) {
            Ok(z) => {
                let plan = artpack::install_plan(&z, &self.layout.artpacks());
                self.modal = Some(Modal::Confirm {
                    plan,
                    then: Pending::ArtPack(z),
                });
            }
            Err(e) => self.info("Not an art pack", e),
        }
    }

    fn run_pending(&mut self, ctx: &egui::Context, p: Pending, plan: Plan) {
        match p {
            Pending::Import(ip) => {
                let d2k = self.d2k().unwrap_or_else(|| PathBuf::from("d2k"));
                let log = paths::launcher_log_dir().join("opend2k-import.log");
                self.push_log(format!("--- {}", ip.plan.title));
                self.job = Some(Job::spawn(
                    ctx,
                    Kind::Import,
                    ip.plan.title.clone(),
                    move |rep| {
                        import::execute(&ip, &d2k, Some(&log), &mut |e| match e {
                            import::Event::Progress(f, t) => rep.send(Msg::Progress(f, t)),
                            import::Event::Line(l) => rep.send(Msg::Line(l)),
                        })
                        .map(Outcome::Import)
                    },
                ));
            }
            Pending::ArtPack(z) => {
                let dir = self.layout.artpacks();
                self.push_log(format!("--- {}", plan.title));
                self.job = Some(Job::spawn(
                    ctx,
                    Kind::ArtPack,
                    format!("Installing art pack {}", z.name),
                    move |rep| {
                        artpack::install(&z, &dir, &mut |done, total| {
                            rep.send(Msg::Progress(
                                done as f32 / total.max(1) as f32,
                                format!("{done}/{total} files"),
                            ))
                        })
                        .map(Outcome::ArtPack)
                        .map_err(|e| format!("install failed: {e}"))
                    },
                ));
            }
            Pending::Archive(names) => {
                let Some(a) = self.archive.clone() else {
                    return;
                };
                let layout = self.layout.clone();
                self.push_log(format!("--- {}", plan.title));
                self.job = Some(Job::spawn(
                    ctx,
                    Kind::ArtPack,
                    "Installing from the offline archive",
                    move |rep| {
                        let mut n = 0;
                        for name in &names {
                            let item = a
                                .item(name)
                                .ok_or_else(|| format!("no pack {name} in the archive"))?;
                            let dest = archive::install(&a, item, &layout, &mut |p| match p {
                                archive::Progress::Checking(i, f) => {
                                    rep.send(Msg::Progress(f, format!("checking {}", i.title)))
                                }
                                archive::Progress::Unpacking(i, f) => {
                                    rep.send(Msg::Progress(f, format!("unpacking {}", i.title)))
                                }
                            })?;
                            rep.send(Msg::Line(format!(
                                "installed {} {} -> {}",
                                item.name,
                                item.version,
                                dest.display()
                            )));
                            n += 1;
                        }
                        Ok(Outcome::Archive(n))
                    },
                ));
            }
            Pending::Steam => {
                let Some(app) = update::running_appimage() else {
                    return;
                };
                self.push_log(format!("--- {}", plan.title));
                self.job = Some(Job::spawn(
                    ctx,
                    Kind::Steam,
                    "Adding to Steam",
                    move |rep| {
                        let installs = wl_core::steam::find();
                        let was_running = wl_core::steam::running();
                        let flatpak = installs.iter().any(|i| i.flatpak)
                            && !installs.iter().any(|i| !i.flatpak);
                        if was_running {
                            rep.send(Msg::Progress(0.2, "Closing Steam".into()));
                            wl_core::steam::shutdown(flatpak, std::time::Duration::from_secs(60))?;
                        }
                        let mut n = 0;
                        for inst in &installs {
                            for user in &inst.users {
                                let mut sc = steam_shortcut(&app);
                                sc.icon = user
                                    .join("config/grid")
                                    .join(format!("{}_icon.png", sc.app_id()));
                                rep.send(Msg::Progress(0.6, format!("Writing {}", user.display())));
                                wl_core::steam::add(user, &sc, STEAM_ART)?;
                                rep.send(Msg::Line(format!("added to {}", user.display())));
                                n += 1;
                            }
                        }
                        if was_running {
                            rep.send(Msg::Progress(0.9, "Starting Steam".into()));
                            wl_core::steam::start(flatpak)?;
                        }
                        Ok(Outcome::Steam(n, was_running))
                    },
                ));
            }
            Pending::Download3d => {
                let Some(version) = download::bundled_game_version() else {
                    return;
                };
                let dir = download::release_dir(
                    &download::archive_root(self.cfg.archive_dir.as_deref()),
                    &version,
                );
                let layout = self.layout.clone();
                self.push_log(format!("--- {}", plan.title));
                self.job = Some(Job::spawn(
                    ctx,
                    Kind::ArtPack,
                    "Getting the 3D art",
                    move |rep| {
                        let mut status = String::new();
                        let a = download::download_3d(&version, &dir, &mut |e| match e {
                            download::Event::Status(t) => {
                                rep.send(Msg::Line(t.clone()));
                                rep.send(Msg::Progress(0.0, t.clone()));
                                status = t;
                            }
                            download::Event::Progress(f, t) => {
                                rep.send(Msg::Progress(f, format!("{status}: {t}")))
                            }
                        })?;
                        let mut n = 0;
                        for i in a.items.iter().filter(|i| i.for3d && !i.up_to_date(&layout)) {
                            let dest = archive::install(&a, i, &layout, &mut |p| match p {
                                archive::Progress::Checking(i, f) => {
                                    rep.send(Msg::Progress(f, format!("Checking {}", i.title)))
                                }
                                archive::Progress::Unpacking(i, f) => {
                                    rep.send(Msg::Progress(f, format!("Installing {}", i.title)))
                                }
                            })?;
                            rep.send(Msg::Line(format!(
                                "installed {} {} -> {}",
                                i.name,
                                i.version,
                                dest.display()
                            )));
                            n += 1;
                        }
                        Ok(Outcome::Archive(n))
                    },
                ));
            }
            Pending::Offline | Pending::OfflineThenPlay => {
                if let Err(e) = plan.apply_edits() {
                    return self.info("Could not change settings.ini", e.to_string());
                }
                self.notice = Some((true, "OpenD2K's update checks are off.".into()));
                if matches!(p, Pending::OfflineThenPlay) {
                    self.play(ctx);
                }
            }
        }
    }

    fn job_finished(&mut self, r: Result<Outcome, String>) {
        match r {
            Ok(Outcome::Import(done)) => {
                done.apply_to(&mut self.cfg);
                self.save_cfg();
                self.notice = Some((true, tilde_text(&done.summary)));
                // Move the wizard on once its step is satisfied.
                match self.page {
                    Page::Wizard(Step::Data) if done.data_dir.is_some() => {
                        self.page = Page::Wizard(Step::Cutscenes)
                    }
                    Page::Wizard(Step::Cutscenes) if done.cutscenes => {
                        self.page = Page::Wizard(Step::ArtPack)
                    }
                    _ => {}
                }
            }
            Ok(Outcome::ArtPack(dir)) => {
                self.notice = Some((true, format!("Installed {}", tilde(&dir))));
            }
            Ok(Outcome::UpdateCheck {
                launcher,
                game_latest,
            }) => {
                let game = download::bundled_game_version().unwrap_or_default();
                let game_note = game_latest.filter(|g| !game.is_empty() && update::is_newer(g, &game)).map(|g| {
                    format!("OpenD2K {g} is out (this launcher has {game}); a launcher update that includes it will show up here.")
                });
                match launcher {
                    Some(rel) => self.modal = Some(Modal::Update { rel, game_note }),
                    None => {
                        let mut body = format!(
                            "You have the newest launcher (v{}).",
                            env!("CARGO_PKG_VERSION")
                        );
                        if let Some(n) = game_note {
                            body = format!("{body}\n\n{n}");
                        }
                        self.info("Up to date", body);
                    }
                }
            }
            Ok(Outcome::Steam(n, restarted)) => {
                let again = if restarted {
                    " Steam is starting again."
                } else {
                    " Start Steam to see it."
                };
                let accounts = if n == 1 {
                    String::new()
                } else {
                    format!(" ({n} Steam accounts)")
                };
                self.info(
                    "Added to Steam",
                    format!("\"{STEAM_NAME}\" is in your Steam library{accounts}, with its art. Play starts the game directly.{again}"),
                );
            }
            Ok(Outcome::Updated(version)) => {
                self.modal = Some(Modal::Restart { version });
            }
            Ok(Outcome::Archive(n)) => {
                self.archive = archive::find(self.cfg.archive_dir.as_deref());
                self.notice = Some((
                    true,
                    format!(
                        "Installed {n} pack{} from the offline archive.",
                        if n == 1 { "" } else { "s" }
                    ),
                ));
            }
            Ok(Outcome::Game { ok: true, .. }) => {
                self.notice = Some((true, "The game exited normally.".into()))
            }
            Ok(Outcome::Game {
                ok: false,
                status,
                tail,
                log,
            }) => {
                self.notice = Some((false, format!("The game exited with {status}.")));
                self.modal = Some(Modal::GameFailed { status, tail, log });
            }
            Err(e) => {
                self.push_log(format!("error: {e}"));
                self.notice = Some((false, e.clone()));
                self.info("That did not work", e);
            }
        }
    }

    fn set_preset(&mut self, p: Option<Preset>) {
        if p == Some(Preset::ThreeD) {
            if let Vulkan::Missing(why) = &self.vulkan {
                self.modal = Some(Modal::Vulkan3d { why: why.clone() });
                return;
            }
        }
        self.cfg.preset = p;
        self.save_cfg();
    }

    fn play(&mut self, ctx: &egui::Context) {
        let Some(d2k) = self.d2k() else {
            return self.info(
                "OpenD2K not found",
                "Set the path of d2k under Advanced (or $OPEND2K_BIN).",
            );
        };
        for p in launch::check(&self.cfg, &self.layout) {
            if p.blocking() {
                return self.info("Cannot start yet", p.message());
            }
            if !matches!(p, Problem::NoVulkan(_)) {
                self.push_log(format!("warning: {}", p.message()));
            }
        }
        let ini = self.layout.settings_ini();
        if !settings::is_offline(&ini) {
            match settings::offline_plan(&ini) {
                Ok(plan) => {
                    self.modal = Some(Modal::Confirm {
                        plan,
                        then: Pending::OfflineThenPlay,
                    })
                }
                Err(e) => self.info("Cannot read settings.ini", e.to_string()),
            }
            return;
        }
        let args = launch::args(&self.cfg, &self.layout, &[]);
        let shown: Vec<String> = args.iter().map(|a| wl_core::plan::quote(a)).collect();
        self.push_log(format!("--- {} {}", d2k.display(), shown.join(" ")));
        let log = paths::launcher_log_dir().join("opend2k.log");
        self.job = Some(Job::spawn(
            ctx,
            Kind::Game,
            "Dune 2000 is running",
            move |rep| {
                let cmd = launch::command(&d2k, &args);
                let r = wl_core::process::run_logged(cmd, Some(&log), &mut |l| {
                    rep.send(Msg::Line(l.to_string()))
                })
                .map_err(|e| e.to_string())?;
                Ok(Outcome::Game {
                    ok: r.success(),
                    status: r.status.to_string(),
                    tail: r.tail,
                    log,
                })
            },
        ));
    }

    // ---- frame ---------------------------------------------------------------------------

    fn poll_job(&mut self) {
        let Some(job) = self.job.as_mut() else { return };
        let mut finished = None;
        let mut lines = Vec::new();
        for m in job.drain() {
            match m {
                Msg::Line(l) => lines.push(l),
                Msg::Progress(..) => {}
                Msg::Finished(r) => finished = Some(r),
            }
        }
        for l in lines {
            self.push_log(l);
        }
        if let Some(r) = finished {
            self.job = None;
            self.job_finished(r);
        }
    }

    fn handle_picker(&mut self, ctx: &egui::Context) {
        self.picker.update(ctx);
        let Some(path) = self.picker.take_picked() else {
            return;
        };
        match self.pick_for.take() {
            Some(PickFor::DataFile | PickFor::DataFolder | PickFor::CutsceneFile) => {
                self.source_picked(&path)
            }
            Some(PickFor::ArtPackZip) => self.artpack_picked(&path),
            Some(PickFor::Binary) => {
                self.binary_text = path.display().to_string();
                self.cfg.binary = Some(path);
                self.save_cfg();
            }
            None => {}
        }
    }

    fn modal_ui(&mut self, ctx: &egui::Context) {
        let Some(modal) = self.modal.take() else {
            return;
        };
        let mut keep = true;
        let mut run: Option<(Pending, Plan)> = None;
        let mut preset_3d = false;
        let mut update_now: Option<update::Release> = None;
        let mut restart = false;
        let mut modal = Some(modal);
        let (enter, escape) = ctx.input(|i| {
            (
                i.key_pressed(egui::Key::Enter),
                i.key_pressed(egui::Key::Escape),
            )
        });
        egui::Modal::new(egui::Id::unique("wl-modal")).show(ctx, |ui| {
            ui.set_max_width(640.0);
            match modal.as_ref().unwrap() {
                Modal::Confirm { plan, .. } => {
                    ui.heading(if plan.is_empty() { "Confirm" } else { "These changes will be made" });
                    ui.add_space(4.0);
                    egui::ScrollArea::vertical().max_height(320.0).show(ui, |ui| {
                        ui.add(egui::Label::new(RichText::new(plan.render()).monospace()).wrap());
                    });
                    ui.add_space(8.0);
                    ui.horizontal(|ui| {
                        if ui.button(RichText::new("Apply").strong()).clicked() || enter {
                            if let Some(Modal::Confirm { plan, then }) = modal.take() {
                                run = Some((then, plan));
                            }
                            keep = false;
                        }
                        if ui.button("Cancel").clicked() || escape {
                            keep = false;
                        }
                    });
                }
                Modal::Update { rel, game_note } => {
                    ui.heading(format!("Launcher {} is available", rel.version));
                    ui.label(theme::weak(format!(
                        "You have {}. The new AppImage ({} MB) replaces this one; your games, settings and art stay as they are.",
                        env!("CARGO_PKG_VERSION"),
                        rel.size >> 20
                    )));
                    if !rel.notes.is_empty() {
                        ui.add_space(4.0);
                        egui::ScrollArea::vertical().max_height(220.0).show(ui, |ui| {
                            // Release notes are Markdown; show them as plain text.
                            let plain = rel.notes.replace("**", "").replace('`', "").replace("\n- ", "\n•  ");
                            let plain = plain.strip_prefix("- ").map(|r| format!("•  {r}")).unwrap_or(plain);
                            ui.add(egui::Label::new(plain).wrap());
                        });
                    }
                    if let Some(n) = game_note {
                        ui.label(theme::weak(n.as_str()));
                    }
                    ui.add_space(8.0);
                    ui.horizontal(|ui| {
                        if ui.add(theme::primary("Download and install", 16.0)).clicked() || enter {
                            update_now = Some(rel.clone());
                            keep = false;
                        }
                        if ui.button("Later").clicked() || escape {
                            keep = false;
                        }
                    });
                }
                Modal::Restart { version } => {
                    ui.heading(format!("Updated to {version}"));
                    ui.label("Restart the launcher to use the new version.");
                    ui.horizontal(|ui| {
                        if ui.add(theme::primary("Restart now", 16.0)).clicked() || enter {
                            restart = true;
                            keep = false;
                        }
                        if ui.button("Later").clicked() || escape {
                            keep = false;
                        }
                    });
                }
                Modal::Info { title, body } => {
                    ui.heading(title.as_str());
                    ui.add(egui::Label::new(body.as_str()).wrap());
                    if ui.button("OK").clicked() || enter || escape {
                        keep = false;
                    }
                }
                Modal::GameFailed { status, tail, log } => {
                    ui.heading(format!("The game exited with {status}"));
                    ui.label(format!("Last {} lines (full log: {}):", tail.len(), log.display()));
                    egui::ScrollArea::vertical().max_height(360.0).stick_to_bottom(true).show(ui, |ui| {
                        ui.add(egui::Label::new(RichText::new(tail.join("\n")).monospace()).wrap());
                    });
                    if ui.button("Close").clicked() || enter || escape {
                        keep = false;
                    }
                }
                Modal::Vulkan3d { why } => {
                    ui.heading("3D may not start");
                    ui.add(egui::Label::new(format!(
                        "3D mode renders with Vulkan, and {why}. Without it the game falls back to 2D."
                    ))
                    .wrap());
                    ui.horizontal(|ui| {
                        if ui.button("Use 3D anyway").clicked() {
                            preset_3d = true;
                            keep = false;
                        }
                        if ui.button("Cancel").clicked() || escape {
                            keep = false;
                        }
                    });
                }
            }
        });
        if keep {
            self.modal = modal;
        }
        if preset_3d {
            self.cfg.preset = Some(Preset::ThreeD);
            self.save_cfg();
        }
        if let Some((p, plan)) = run {
            self.run_pending(ctx, p, plan);
        }
        if let Some(rel) = update_now {
            self.install_update(ctx, rel);
        }
        if restart {
            self.restart(ctx);
        }
    }

    fn header_ui(&mut self, ui: &mut egui::Ui) {
        let icon = self
            .icon
            .get_or_insert_with(|| {
                let data = eframe::icon_data::from_png_bytes(include_bytes!("../assets/icon.png"))
                    .expect("icon.png");
                let img = egui::ColorImage::from_rgba_unmultiplied(
                    [data.width as usize, data.height as usize],
                    &data.rgba,
                );
                ui.ctx()
                    .load_texture("wl-icon", img, egui::TextureOptions::LINEAR)
            })
            .clone();
        let ctx = ui.ctx().clone();
        ui.horizontal(|ui| {
            ui.add(egui::Image::new(&icon).fit_to_exact_size(egui::vec2(44.0, 44.0)));
            ui.vertical(|ui| {
                ui.label(RichText::new("OPEND2K").family(theme::bold()).size(24.0).color(theme::SPICE).extra_letter_spacing(2.0));
                ui.label(theme::weak("Dune 2000 launcher"));
            });
            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                let checking = self.job.as_ref().is_some_and(|j| j.kind == Kind::Update);
                if ui
                    .add_enabled(!self.busy(), egui::Button::new(if checking { "Checking…" } else { "Check for updates" }))
                    .on_hover_text("Looks for a newer version of this launcher on GitHub (only when you press it)")
                    .clicked()
                {
                    self.check_updates(&ctx);
                }
                let game = download::bundled_game_version().map(|g| format!(" · OpenD2K {g}")).unwrap_or_default();
                ui.label(theme::weak(format!("v{}{game}", env!("CARGO_PKG_VERSION"))));
            });
        });
    }

    fn check_updates(&mut self, ctx: &egui::Context) {
        self.job = Some(Job::spawn(
            ctx,
            Kind::Update,
            "Checking for updates",
            |_| {
                let launcher = update::check(
                    &update::Channel::opend2k_launcher(),
                    env!("CARGO_PKG_VERSION"),
                )?;
                let game_latest = download::latest_game_version().ok();
                Ok(Outcome::UpdateCheck {
                    launcher,
                    game_latest,
                })
            },
        ));
    }

    fn install_update(&mut self, ctx: &egui::Context, rel: update::Release) {
        let Some(target) = update::running_appimage() else {
            return self.info(
                "Not running from an AppImage",
                format!(
                    "Updates replace the AppImage file. Get version {} from {}",
                    rel.version, rel.page
                ),
            );
        };
        self.push_log(format!(
            "--- updating {} to {}",
            target.display(),
            rel.version
        ));
        self.job = Some(Job::spawn(
            ctx,
            Kind::Update,
            format!("Downloading launcher {}", rel.version),
            move |rep| {
                update::install(&rel, &target, &mut |got, total| {
                    let t = total.unwrap_or(0);
                    let f = if t > 0 { got as f32 / t as f32 } else { 0.0 };
                    rep.send(Msg::Progress(
                        f.min(1.0),
                        format!("{} / {} MB", got >> 20, t >> 20),
                    ));
                })?;
                Ok(Outcome::Updated(rel.version.clone()))
            },
        ));
    }

    /// Starts the (new) AppImage and closes this window.
    fn restart(&mut self, ctx: &egui::Context) {
        let Some(app) = update::running_appimage() else {
            return;
        };
        let mut cmd = Command::new(&app);
        // The new copy's runtime sets these itself.
        for v in ["APPDIR", "APPIMAGE", "ARGV0", "OWD"] {
            cmd.env_remove(v);
        }
        match cmd.spawn() {
            Ok(_) => ctx.send_viewport_cmd(egui::ViewportCommand::Close),
            Err(e) => self.info(
                "Could not restart",
                format!("{e}. Start the launcher again by hand."),
            ),
        }
    }

    fn job_panel(&mut self, ui: &mut egui::Ui) {
        egui::Panel::bottom("wl-log")
            .resizable(true)
            .default_size(150.0)
            .show(ui, |ui| {
                if let Some(job) = &self.job {
                    ui.horizontal(|ui| {
                        ui.spinner();
                        ui.label(RichText::new(&job.title).strong());
                    });
                    if let Some((f, t)) = &job.progress {
                        ui.add(egui::ProgressBar::new(*f).fill(theme::SPICE).text(
                            RichText::new(format!("{t}  ({:.0}%)", f * 100.0)).color(theme::SAND),
                        ));
                    }
                }
                egui::CollapsingHeader::new("Log")
                    .default_open(self.job.is_some())
                    .show(ui, |ui| {
                        egui::ScrollArea::vertical()
                            .stick_to_bottom(true)
                            .auto_shrink([false, true])
                            .show(ui, |ui| {
                                for l in &self.log {
                                    ui.label(RichText::new(l).monospace().small());
                                }
                            });
                    });
            });
    }

    fn notice_ui(&self, ui: &mut egui::Ui) {
        if let Some((ok, text)) = &self.notice {
            let c = if *ok {
                ok_color(ui)
            } else {
                ui.visuals().error_fg_color
            };
            ui.add(egui::Label::new(RichText::new(text).color(c)).wrap());
        }
    }

    fn source_buttons(
        &mut self,
        ui: &mut egui::Ui,
        file_label: &str,
        file_for: PickFor,
        folder: bool,
    ) {
        ui.add_enabled_ui(!self.busy(), |ui| {
            ui.horizontal(|ui| {
                if ui.add(theme::primary(file_label, 16.0)).clicked() {
                    self.open_picker(file_for);
                }
                if folder && ui.button("Choose folder…").clicked() {
                    self.open_picker(PickFor::DataFolder);
                }
            });
        });
    }

    /// The one button for the 3D art: Install (the backup is there), Download (it is not), or a
    /// line saying it is installed.
    fn three_d_button(&mut self, ui: &mut egui::Ui) {
        let big = |t: String| theme::primary(t, 18.0).min_size(egui::vec2(280.0, 40.0));
        let archive = self.archive.clone();
        let complete = archive
            .as_ref()
            .filter(|a| a.items.iter().filter(|i| i.for3d).all(|i| i.present()));
        if let Some(a) = complete {
            let missing = missing_3d(a, &self.layout);
            if missing.is_empty() {
                ui.label(
                    RichText::new("The 3D art is installed.")
                        .color(ok_color(ui))
                        .strong(),
                );
                return;
            }
            let mb: u64 = a
                .items
                .iter()
                .filter(|i| missing.contains(&i.name))
                .map(|i| i.size)
                .sum::<u64>()
                >> 20;
            if ui
                .add_enabled(!self.busy(), big(format!("Install the 3D art ({mb} MB)")))
                .clicked()
            {
                let items: Vec<&archive::Item> = missing.iter().filter_map(|n| a.item(n)).collect();
                let plan = archive::install_plan(a, &items, &self.layout);
                self.modal = Some(Modal::Confirm {
                    plan,
                    then: Pending::Archive(missing.clone()),
                });
            }
            let src = if bundled(a) {
                "included in this AppImage".to_string()
            } else {
                format!("from your backup in {}", tilde(&a.dir))
            };
            ui.label(RichText::new(format!("Nothing is downloaded: {src}.")).weak());
            return;
        }
        if artpack::has_3d_pack(&self.layout.artpacks()) {
            ui.label(
                RichText::new("The 3D art is installed.")
                    .color(ok_color(ui))
                    .strong(),
            );
            return;
        }
        match download::bundled_game_version() {
            Some(v) => {
                let dir = download::release_dir(
                    &download::archive_root(self.cfg.archive_dir.as_deref()),
                    &v,
                );
                if ui
                    .add_enabled(!self.busy(), big("Download the 3D art (about 1 GB)".into()))
                    .clicked()
                {
                    self.modal = Some(Modal::Confirm {
                        plan: download::plan_3d(&v, &dir, &self.layout),
                        then: Pending::Download3d,
                    });
                }
                ui.label(
                    RichText::new(format!(
                        "From OpenD2K's {v} release on GitHub. The zips are kept in {} as a backup, so this is needed only once.",
                        tilde(&dir)
                    ))
                    .weak(),
                );
            }
            None => {
                ui.label(RichText::new("Downloading is available in the AppImage; here, import art pack zips below.").weak());
            }
        }
    }

    /// The offline archive's packs: what is there, what is installed, Install buttons.
    fn archive_ui(&mut self, ui: &mut egui::Ui) {
        let Some(a) = self.archive.clone() else {
            ui.label(
                RichText::new(
                    "No offline archive found. Keep the offline-archive folder made by \
                     fetch-offline-archive.sh next to the AppImage, or set its place under Advanced.",
                )
                .weak(),
            );
            return;
        };
        let where_ = if bundled(&a) {
            "included in this AppImage".to_string()
        } else {
            format!("in {}", tilde(&a.dir))
        };
        ui.label(RichText::new(format!("OpenD2K {} art packs, {where_}", a.version)).weak());
        let ok = ok_color(ui);
        let warn = ui.visuals().warn_fg_color;
        let mut chosen: Option<Vec<String>> = None;
        egui::Grid::new("archive")
            .num_columns(4)
            .spacing([14.0, 4.0])
            .striped(true)
            .show(ui, |ui| {
                for i in &a.items {
                    ui.label(&i.title).on_hover_text(&i.name);
                    ui.label(format!(
                        "{} MB{}",
                        i.size >> 20,
                        if i.for3d { " · 3D" } else { "" }
                    ));
                    let installed = i.installed_version(&self.layout);
                    let label = if installed.is_some() {
                        "Reinstall"
                    } else {
                        "Install"
                    };
                    if ui
                        .add_enabled(!self.busy() && i.present(), egui::Button::new(label))
                        .clicked()
                    {
                        chosen = Some(vec![i.name.clone()]);
                    }
                    match (&installed, i.present()) {
                        (_, false) => value(ui, "not in the archive", Some(warn)),
                        (Some(v), _) if *v == i.version => value(ui, "installed", Some(ok)),
                        (Some(v), _) if v.is_empty() => {
                            value(ui, "installed (version unknown)", None)
                        }
                        (Some(v), _) => value(
                            ui,
                            &format!("installed {v}, archive has {}", i.version),
                            Some(warn),
                        ),
                        (None, _) => value(ui, "not installed", None),
                    }
                    ui.end_row();
                }
            });
        let missing3d: Vec<String> = a
            .items
            .iter()
            .filter(|i| i.for3d && i.present() && !i.up_to_date(&self.layout))
            .map(|i| i.name.clone())
            .collect();
        if !missing3d.is_empty()
            && ui
                .add_enabled(!self.busy(), egui::Button::new("Install everything for 3D"))
                .clicked()
        {
            chosen = Some(missing3d);
        }
        if let Some(names) = chosen {
            let items: Vec<&archive::Item> = names.iter().filter_map(|n| a.item(n)).collect();
            let plan = archive::install_plan(&a, &items, &self.layout);
            self.modal = Some(Modal::Confirm {
                plan,
                then: Pending::Archive(names),
            });
        }
    }

    fn preset_ui(&mut self, ui: &mut egui::Ui) {
        let has3d = artpack::has_3d_pack(&self.layout.artpacks());
        let mut choice = self.cfg.preset;
        for p in Preset::ALL {
            let enabled = p != Preset::ThreeD || has3d;
            let r = ui.add_enabled(
                enabled,
                egui::RadioButton::new(choice == Some(p), p.label()),
            );
            let r = if enabled {
                r
            } else {
                r.on_disabled_hover_text("Import the OpenD2K 3D art pack first.")
            };
            if r.clicked() {
                choice = Some(p);
            }
        }
        if ui
            .radio(
                choice.is_none(),
                "Let the game decide (its Options > Graphics)",
            )
            .clicked()
        {
            choice = None;
        }
        if choice != self.cfg.preset {
            self.set_preset(choice);
        }
        if !has3d {
            ui.label(
                RichText::new("3D needs the OpenD2K 3D art pack (pack.ini + models/ + DATA/).")
                    .weak(),
            );
        }
        if let Vulkan::Missing(why) = &self.vulkan {
            ui.label(RichText::new(format!("Vulkan: {why}.")).weak());
        }
    }

    // ---- pages ---------------------------------------------------------------------------

    fn wizard_ui(&mut self, ui: &mut egui::Ui, step: Step) {
        ui.horizontal(|ui| {
            let at = Step::ALL.iter().position(|s| *s == step).unwrap_or(0);
            for (i, s) in Step::ALL.iter().enumerate() {
                let (fill, text) = match i.cmp(&at) {
                    std::cmp::Ordering::Less => (theme::WIDGET, theme::OK),
                    std::cmp::Ordering::Equal => (theme::SPICE, theme::INK),
                    std::cmp::Ordering::Greater => (theme::CARD, theme::DUNE),
                };
                let mark = if i < at {
                    "✔".to_string()
                } else {
                    (i + 1).to_string()
                };
                egui::Frame::NONE
                    .fill(fill)
                    .corner_radius(egui::CornerRadius::same(14))
                    .inner_margin(egui::Margin::symmetric(12, 4))
                    .show(ui, |ui| {
                        ui.label(
                            RichText::new(format!("{mark}  {}", s.title()))
                                .family(theme::bold())
                                .color(text),
                        );
                    });
                if i + 1 < Step::ALL.len() {
                    ui.label(theme::weak("—"));
                }
            }
        });
        ui.add_space(12.0);
        match step {
            Step::Data => {
                ui.heading("Where is your Dune 2000?");
                ui.label(theme::weak(
                    "Nothing is copied or changed until you have seen the plan and pressed Apply.",
                ));
                ui.add_space(8.0);
                ui.label(
                    RichText::new("Your PC CD as a disc image")
                        .family(theme::bold())
                        .size(17.0),
                );
                ui.label(
                    "Choose the .cue file. It is the small text file next to the big .bin, and it tells \
                     the launcher which .bin to read. No .cue? Then choose the .bin itself, or the .iso. \
                     The launcher works out the rest, and also tells a PC disc from a PlayStation one.",
                );
                ui.add_space(6.0);
                ui.label(RichText::new("Or").family(theme::bold()).size(17.0));
                ui.label("• the mounted disc, or a folder copied from it: Choose folder…");
                ui.label(
                    "• an installed Dune 2000 folder (the one that contains data/): Choose folder…",
                );
                ui.label("• the Dune 2000 Gruntmods Edition installer (.exe)");
                ui.add_space(8.0);
                self.source_buttons(
                    ui,
                    "Choose .cue / .bin / .iso or installer…",
                    PickFor::DataFile,
                    true,
                );
                let mut in_place = self.cfg.folder_mode == FolderMode::Link;
                if ui
                    .checkbox(
                        &mut in_place,
                        "Use an installed folder where it is (don't copy it)",
                    )
                    .changed()
                {
                    self.cfg.folder_mode = if in_place {
                        FolderMode::Link
                    } else {
                        FolderMode::Copy
                    };
                    self.save_cfg();
                }
                if let Some(d) = &self.cfg.data_dir {
                    ui.label(
                        RichText::new(format!("Current game data: {}", tilde(d)))
                            .color(ok_color(ui)),
                    );
                }
            }
            Step::Cutscenes => {
                ui.heading("Cutscenes (optional)");
                match launch::cutscene_source(&self.cfg, &self.layout) {
                    Some(s) => {
                        ui.label(
                            RichText::new(format!("Found: {}.", tilde_text(&s)))
                                .color(ok_color(ui)),
                        );
                    }
                    None => {
                        ui.label("No cutscenes yet. The PC CD includes them; the Gruntmods Edition does not.");
                    }
                }
                ui.label("You can add a Gruntmods cutscene installer (.exe) or a PlayStation disc image (.cue/.bin/.iso).");
                ui.add_space(6.0);
                self.source_buttons(
                    ui,
                    "Choose cutscene installer or PlayStation image…",
                    PickFor::CutsceneFile,
                    false,
                );
            }
            Step::ArtPack => {
                ui.heading("3D art (optional)");
                ui.label(
                    "OpenD2K's art packs add redesigned units and buildings, and the 3D mode.",
                );
                ui.add_space(6.0);
                self.three_d_button(ui);
                ui.add_space(6.0);
                egui::CollapsingHeader::new("Details")
                    .default_open(self.archive.is_none())
                    .show(ui, |ui| {
                        self.archive_ui(ui);
                        ui.add_space(6.0);
                        ui.add_enabled_ui(!self.busy(), |ui| {
                            if ui.button("Import an art pack zip…").clicked() {
                                self.open_picker(PickFor::ArtPackZip);
                            }
                        });
                    });
            }
            Step::Graphics => {
                ui.heading("Graphics preset");
                self.preset_ui(ui);
                ui.add_space(8.0);
                if settings::is_offline(&self.layout.settings_ini()) {
                    ui.label(RichText::new("OpenD2K's update checks are off.").color(ok_color(ui)));
                } else {
                    ui.label("OpenD2K's update checks will be turned off in settings.ini before the first start (you will see the change).");
                }
            }
        }
        ui.add_space(10.0);
        self.notice_ui(ui);
        ui.add_space(10.0);
        ui.separator();
        ui.add_enabled_ui(!self.busy(), |ui| {
            ui.horizontal(|ui| {
                if let Some(p) = step.prev() {
                    if ui.button("‹ Back").clicked() {
                        self.page = Page::Wizard(p);
                        self.notice = None;
                    }
                }
                let ready = step != Step::Data || self.cfg.data_dir.is_some();
                match step.next() {
                    Some(n) => {
                        let label = if ready { "Next ›" } else { "Skip ›" };
                        let r = ui.button(label);
                        let r = if ready {
                            r
                        } else {
                            r.on_hover_text("OpenD2K will then look for the game itself and ask for it on its own data page.")
                        };
                        if r.clicked() {
                            self.page = Page::Wizard(n);
                            self.notice = None;
                        }
                    }
                    None => {
                        if ui.button(RichText::new("Finish").strong()).clicked() {
                            self.cfg.setup_done = true;
                            self.save_cfg();
                            self.page = Page::Main;
                            self.notice = None;
                        }
                    }
                }
            });
        });
    }

    fn main_ui(&mut self, ui: &mut egui::Ui) {
        let ctx = ui.ctx().clone();
        ui.horizontal(|ui| {
            let running = self.job.as_ref().is_some_and(|j| j.kind == Kind::Game);
            let play = theme::primary(if running { "Running…" } else { "▶  PLAY" }, 24.0)
                .min_size(egui::vec2(190.0, 56.0));
            if ui.add_enabled(!self.busy(), play).clicked() {
                self.play(&ctx);
            }
            ui.add_space(8.0);
            ui.vertical(|ui| {
                let preset = self
                    .cfg
                    .preset
                    .map(|p| p.label())
                    .unwrap_or("the game's own graphics setting");
                ui.add_space(6.0);
                ui.label(RichText::new("Dune 2000").family(theme::bold()).size(20.0));
                ui.label(theme::weak(format!("Starts OpenD2K with {preset}.")));
                let in_steam = self.job.as_ref().is_some_and(|j| j.kind == Kind::Steam);
                if ui
                    .add_enabled(!self.busy(), egui::Button::new(if in_steam { "Adding to Steam…" } else { "Add to Steam" }))
                    .on_hover_text("Puts Dune 2000 in your Steam library, with art; it starts straight into the game")
                    .clicked()
                {
                    self.add_to_steam();
                }
                self.notice_ui(ui);
            });
        });
        ui.add_space(8.0);

        let ok = ok_color(ui);
        let warn = ui.visuals().warn_fg_color;
        ui.add_space(4.0);
        theme::card(ui, "Game", |ui| {
            egui::Grid::new("status")
                    .num_columns(3)
                    .spacing([16.0, 6.0])
                    .striped(true)
                    .show(ui, |ui| {
                        let busy = self.busy();
                        ui.label("Game data");
                        ui.horizontal(|ui| {
                            if ui
                                .add_enabled(!busy, egui::Button::new("Import…"))
                                .on_hover_text(
                                    "A disc image (the .cue; or the .bin or .iso) or an installer (.exe)",
                                )
                                .clicked()
                            {
                                self.open_picker(PickFor::DataFile);
                            }
                            if ui
                                .add_enabled(!busy, egui::Button::new("Folder…"))
                                .on_hover_text(
                                    "A mounted disc, a copied CD folder or an installed game",
                                )
                                .clicked()
                            {
                                self.open_picker(PickFor::DataFolder);
                            }
                        });
                        match &self.cfg.data_dir {
                            Some(d) if source::normalize_data_dir(d).is_some() => {
                                value(ui, &tilde(d), Some(ok))
                            }
                            Some(d) => value(ui, &format!("missing: {}", tilde(d)), Some(warn)),
                            None => {
                                value(ui, "not imported: OpenD2K looks in its usual places", None)
                            }
                        }
                        ui.end_row();

                        ui.label("Cutscenes");
                        if ui
                            .add_enabled(!busy, egui::Button::new("Add…"))
                            .on_hover_text(
                                "A Gruntmods cutscene installer (.exe) or a PlayStation disc image",
                            )
                            .clicked()
                        {
                            self.open_picker(PickFor::CutsceneFile);
                        }
                        match launch::cutscene_source(&self.cfg, &self.layout) {
                            Some(s) => value(ui, &tilde_text(&s), Some(ok)),
                            None => value(ui, "none", None),
                        }
                        ui.end_row();

                        ui.label("Art packs");
                        if ui
                            .add_enabled(!busy, egui::Button::new("Import zip…"))
                            .clicked()
                        {
                            self.open_picker(PickFor::ArtPackZip);
                        }
                        let packs = artpack::installed(&self.layout.artpacks());
                        if packs.is_empty() {
                            value(ui, "none", None);
                        } else {
                            let names: Vec<String> = packs
                                .iter()
                                .map(|p| {
                                    format!("{}{}", p.name, if p.three_d { " (3D)" } else { "" })
                                })
                                .collect();
                            value(ui, &names.join(", "), Some(ok));
                        }
                        ui.end_row();

                        ui.label("Update checks");
                        let ini = self.layout.settings_ini();
                        if settings::is_offline(&ini) {
                            ui.label("");
                            value(ui, "off", Some(ok));
                        } else {
                            if ui
                                .add_enabled(!busy, egui::Button::new("Turn off…"))
                                .clicked()
                            {
                                match settings::offline_plan(&ini) {
                                    Ok(plan) => {
                                        self.modal = Some(Modal::Confirm {
                                            plan,
                                            then: Pending::Offline,
                                        })
                                    }
                                    Err(e) => self.info("Cannot read settings.ini", e.to_string()),
                                }
                            }
                            value(ui, "on (turned off before the first start)", Some(warn));
                        }
                        ui.end_row();
                    });
        });
        ui.add_space(10.0);
        theme::card(ui, "3D art", |ui| {
            self.three_d_button(ui);
            if self.archive.is_some() {
                ui.add_space(4.0);
                egui::CollapsingHeader::new("Packs").show(ui, |ui| self.archive_ui(ui));
            }
        });
        ui.add_space(10.0);
        theme::card(ui, "Graphics", |ui| {
            ui.add_enabled_ui(!self.busy(), |ui| self.preset_ui(ui));
        });
        ui.add_space(10.0);
        theme::card(ui, "Settings", |ui| {
            egui::CollapsingHeader::new("Advanced")
                .default_open(self.d2k().is_none())
                .show(ui, |ui| {
                    egui::Grid::new("adv")
                        .num_columns(2)
                        .spacing([16.0, 6.0])
                        .show(ui, |ui| {
                            ui.label("d2k program");
                            ui.horizontal(|ui| {
                                let r = ui.add(
                                    egui::TextEdit::singleline(&mut self.binary_text)
                                        .hint_text("searched automatically")
                                        .desired_width(360.0),
                                );
                                if r.lost_focus() {
                                    let t = self.binary_text.trim();
                                    self.cfg.binary = (!t.is_empty()).then(|| PathBuf::from(t));
                                    self.save_cfg();
                                }
                                if ui.button("Choose…").clicked() {
                                    self.open_picker(PickFor::Binary);
                                }
                            });
                            ui.end_row();
                            ui.label("");
                            match self.d2k() {
                                Some(p) => {
                                    ui.label(RichText::new(format!("using {}", p.display())).weak())
                                }
                                None => ui.label(
                                    RichText::new("not found: set the path of d2k").color(warn),
                                ),
                            };
                            ui.end_row();

                            ui.label("OpenD2K folder");
                            ui.horizontal(|ui| {
                                let hint = Layout::default_user_dir().display().to_string();
                                let r = ui.add(
                                    egui::TextEdit::singleline(&mut self.user_dir_text)
                                        .hint_text(hint)
                                        .desired_width(360.0),
                                );
                                if r.lost_focus() {
                                    let t = self.user_dir_text.trim();
                                    let new = (!t.is_empty()).then(|| PathBuf::from(t));
                                    if new != self.cfg.user_dir {
                                        self.cfg.user_dir = new;
                                        self.layout = Layout::new(self.cfg.user_dir.as_deref());
                                        self.save_cfg();
                                    }
                                }
                            });
                            ui.end_row();

                            ui.label("Installed folders");
                            let mut in_place = self.cfg.folder_mode == FolderMode::Link;
                            if ui
                                .checkbox(&mut in_place, "use where they are instead of copying")
                                .changed()
                            {
                                self.cfg.folder_mode = if in_place {
                                    FolderMode::Link
                                } else {
                                    FolderMode::Copy
                                };
                                self.save_cfg();
                            }
                            ui.end_row();

                            ui.label("Offline archive");
                            ui.horizontal(|ui| {
                                let r = ui.add(
                                    egui::TextEdit::singleline(&mut self.archive_text)
                                        .hint_text("offline-archive next to the AppImage")
                                        .desired_width(360.0),
                                );
                                if r.lost_focus() {
                                    let t = self.archive_text.trim();
                                    let new = (!t.is_empty()).then(|| PathBuf::from(t));
                                    if new != self.cfg.archive_dir {
                                        self.cfg.archive_dir = new;
                                        self.save_cfg();
                                        self.archive =
                                            archive::find(self.cfg.archive_dir.as_deref());
                                    }
                                }
                            });
                            ui.end_row();

                            ui.label("Launcher settings");
                            ui.label(RichText::new(self.cfg_file.display().to_string()).weak());
                            ui.end_row();
                        });
                    if ui
                        .add_enabled(
                            !self.busy(),
                            egui::Button::new("Run the setup wizard again"),
                        )
                        .clicked()
                    {
                        self.page = Page::Wizard(Step::Data);
                        self.notice = None;
                    }
                });
        });
    }
}

impl eframe::App for App {
    fn ui(&mut self, ui: &mut egui::Ui, _frame: &mut eframe::Frame) {
        let ctx = ui.ctx().clone();
        self.poll_job();
        let dropped: Vec<PathBuf> = ctx.input(|i| {
            i.raw
                .dropped_files
                .iter()
                .map(|f| f.path().to_path_buf())
                .filter(|p| !p.as_os_str().is_empty())
                .collect()
        });
        if let Some(p) = self
            .pending_open
            .take()
            .or_else(|| dropped.into_iter().next())
        {
            self.open_path(&p);
        }
        egui::Panel::top("wl-top")
            .frame(
                egui::Frame::NONE
                    .fill(theme::BG)
                    .inner_margin(egui::Margin::symmetric(16, 10)),
            )
            .show(ui, |ui| self.header_ui(ui));
        self.job_panel(ui);
        egui::CentralPanel::default().show(ui, |ui| {
            egui::ScrollArea::vertical().show(ui, |ui| match self.page {
                Page::Wizard(step) => self.wizard_ui(ui, step),
                Page::Main => self.main_ui(ui),
            });
        });
        self.handle_picker(&ctx);
        self.modal_ui(&ctx);
    }
}
