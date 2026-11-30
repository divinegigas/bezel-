//! `westwood-launcher opend2k ...`: the milestone-1 command-line front end. Every command that
//! writes anything shows its plan first and asks (or needs `--yes`).

use clap::{Parser, Subcommand};
use game_d2k::config::{Config, FolderMode};
use game_d2k::import::{self, Action};

use game_d2k::paths::{self, Layout};
use game_d2k::settings::{self, Preset};
use game_d2k::{archive, artpack, launch, source, system};
use std::io::{self, BufRead, IsTerminal, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, ExitCode};
use wl_core::{Ini, Plan};

#[derive(Parser)]
#[command(
    name = "westwood-launcher",
    version,
    about = "Offline launcher for open-source Westwood game rebuilds"
)]
struct Cli {
    #[command(subcommand)]
    game: Game,
}

#[derive(Subcommand)]
enum Game {
    /// OpenD2K (Dune 2000)
    #[command(name = "opend2k", alias = "d2k")]
    OpenD2k {
        /// Apply changes without asking (the plan is still printed)
        #[arg(long, short = 'y', global = true)]
        yes: bool,
        #[command(subcommand)]
        cmd: D2k,
    },
}

#[derive(Subcommand)]
enum D2k {
    /// What is installed and configured
    Status,
    /// Say what a disc image, folder or installer is, without importing it
    Identify { path: PathBuf },
    /// Import game data: the PC CD (.cue/.bin/.iso, mounted disc, copied folder), an installed
    /// game folder, the Gruntmods installer or a cutscene installer; or a PlayStation image for
    /// its cutscenes
    Import {
        path: PathBuf,
        /// For an installed game folder: use it in place instead of copying it
        #[arg(long)]
        in_place: bool,
    },
    /// Turn off OpenD2K's update checks in settings.ini
    Offline,
    /// Choose the graphics preset passed at launch (original, enhanced, 3d; "game" = leave it to the game)
    Preset { preset: String },
    /// Art packs
    Artpack {
        #[command(subcommand)]
        cmd: ArtpackCmd,
    },
    /// Start the game (arguments after `--` go to d2k)
    Launch {
        #[arg(last = true)]
        extra: Vec<String>,
    },
    /// Set the d2k binary or OpenD2K's user folder
    Config {
        #[arg(long)]
        binary: Option<PathBuf>,
        /// OpenD2K's user folder (--user-dir); "default" for ~/.local/share/OpenD2K/Dune 2000
        #[arg(long)]
        user_dir: Option<String>,
        /// The offline archive folder; "auto" to look next to the AppImage
        #[arg(long)]
        archive: Option<String>,
    },
}

#[derive(Subcommand)]
enum ArtpackCmd {
    /// Install an art pack zip you downloaded (into artpacks/)
    Import { zip: PathBuf },
    /// List installed art packs
    List,
    /// What the offline archive holds and what is installed from it
    Archive,
    /// Install packs from the offline archive (checked against their SHA-256 first)
    InstallArchived {
        /// Pack names from `artpack archive`
        names: Vec<String>,
        /// Everything 3D needs (the main pack and the 3D extras)
        #[arg(long = "3d")]
        three_d: bool,
        /// Everything in the archive
        #[arg(long)]
        all: bool,
    },
}

struct Ctx {
    yes: bool,
    cfg: Config,
    cfg_ini: Ini,
    cfg_file: PathBuf,
    layout: Layout,
}

impl Ctx {
    fn save(&self) -> Result<(), String> {
        self.cfg
            .save(&self.cfg_file, self.cfg_ini.clone())
            .map_err(|e| format!("cannot save {}: {e}", self.cfg_file.display()))
    }
    fn d2k(&self) -> Result<PathBuf, String> {
        system::find_binary(self.cfg.binary.as_deref()).ok_or_else(|| {
            "d2k (OpenD2K) not found: set it with `opend2k config --binary PATH`, or $OPEND2K_BIN".to_string()
        })
    }
    /// Prints the plan; true when the user accepts it (or when it changes nothing in OpenD2K's
    /// folder, e.g. only the launcher's own config).
    fn confirm(&self, plan: &Plan) -> bool {
        print!("{}", plan.render());
        if plan.is_empty() {
            return true;
        }
        if self.yes {
            return true;
        }
        if !io::stdin().is_terminal() {
            println!("Not applied: run again with --yes to apply.");
            return false;
        }
        print!("Apply? [y/N] ");
        let _ = io::stdout().flush();
        let mut line = String::new();
        let _ = io::stdin().lock().read_line(&mut line);
        let ok = matches!(line.trim(), "y" | "Y" | "yes");
        if !ok {
            println!("Nothing changed.");
        }
        ok
    }
}

fn status(ctx: &Ctx) {
    let l = &ctx.layout;
    let yn = |b: bool| if b { "yes" } else { "no" };
    match ctx.d2k() {
        Ok(p) => println!("d2k:            {}", p.display()),
        Err(e) => println!("d2k:            {e}"),
    }
    println!("launcher config: {}", ctx.cfg_file.display());
    println!(
        "OpenD2K folder: {}{}",
        l.user_dir.display(),
        if l.overridden { " (--user-dir)" } else { "" }
    );
    let ini = l.settings_ini();
    println!(
        "settings.ini:   {} (update checks off: {})",
        if ini.exists() {
            "present"
        } else {
            "not created yet"
        },
        yn(settings::is_offline(&ini))
    );
    match &ctx.cfg.data_dir {
        Some(d) => println!(
            "game data:      {} (complete: {})",
            d.display(),
            yn(source::normalize_data_dir(d).is_some())
        ),
        None => println!("game data:      not imported (OpenD2K will search its usual places)"),
    }
    if let Some(p) = &ctx.cfg.ps1_image {
        println!("PS1 cutscenes:  {}", p.display());
    }
    let movies = std::fs::read_dir(l.movies())
        .map(|r| r.count())
        .unwrap_or(0);
    if movies > 0 {
        println!("cutscene files: {movies} in {}", l.movies().display());
    }
    println!(
        "preset:         {}",
        ctx.cfg
            .preset
            .map(|p| p.label())
            .unwrap_or("(the game's own choice)")
    );
    let packs = artpack::installed(&l.artpacks());
    if packs.is_empty() {
        println!("art packs:      none");
    }
    for p in packs {
        println!(
            "art pack:       {}{}",
            p.name,
            if p.three_d {
                " (3D)"
            } else if p.has_pack_ini {
                ""
            } else {
                " (extra)"
            }
        );
    }
    match archive::find(ctx.cfg.archive_dir.as_deref()) {
        Some(a) => println!(
            "offline archive: {} (OpenD2K {})",
            a.dir.display(),
            a.version
        ),
        None => println!("offline archive: not found"),
    }
    match system::vulkan() {
        system::Vulkan::Available { drivers } => {
            println!("vulkan:         yes ({})", drivers.join(", "))
        }
        system::Vulkan::Missing(why) => println!("vulkan:         no: {why}"),
    }
    for p in launch::check(&ctx.cfg, l) {
        println!("warning:        {}", p.message());
    }
}

fn do_import(ctx: &mut Ctx, path: &Path, in_place: bool) -> Result<(), String> {
    // Absolute: the path is stored (PS1 image, data folder) and passed to d2k.
    let path = std::path::absolute(path).map_err(|e| format!("{}: {e}", path.display()))?;
    let src = source::classify(&path)?;
    println!("Source: {}", src.describe());
    let mut cfg = ctx.cfg.clone();
    if in_place {
        cfg.folder_mode = FolderMode::Link;
    }
    // A missing binary only matters for the d2k-run imports.
    let d2k = ctx.d2k();
    let d2k_path = d2k.clone().unwrap_or_else(|_| PathBuf::from("d2k"));
    let ip = import::plan_import(&src, &ctx.layout, &cfg, &d2k_path).map_err(|e| e.to_string())?;
    if matches!(ip.action, Action::RunD2k { .. }) {
        d2k?;
    }
    if !ctx.confirm(&ip.plan) {
        return Ok(());
    }
    let log = paths::launcher_log_dir().join("opend2k-import.log");
    let mut last = -1i32;
    let done = import::execute(&ip, &d2k_path, Some(&log), &mut |e| match e {
        import::Event::Progress(f, text) => {
            let pct = (f * 100.0) as i32;
            if pct / 10 != last / 10 {
                println!("  {pct:3}%  {text}");
                last = pct;
            }
        }
        import::Event::Line(l) => println!("  d2k: {l}"),
    })?;
    println!("{}", done.summary);
    done.apply_to(&mut ctx.cfg);
    ctx.cfg.setup_done = true;
    ctx.save()
}

fn do_offline(ctx: &Ctx) -> Result<(), String> {
    let plan = settings::offline_plan(&ctx.layout.settings_ini()).map_err(|e| e.to_string())?;
    if plan.is_empty() {
        println!("Update checks are already off.");
    } else if ctx.confirm(&plan) {
        plan.apply_edits().map_err(|e| e.to_string())?;
        println!("Update checks are off.");
    }
    Ok(())
}

fn do_preset(ctx: &mut Ctx, preset: &str) -> Result<(), String> {
    ctx.cfg.preset = if preset == "game" {
        None
    } else {
        Some(preset.parse()?)
    };
    if ctx.cfg.preset == Some(Preset::ThreeD) {
        if !artpack::has_3d_pack(&ctx.layout.artpacks()) {
            return Err(launch::Problem::No3dPack.message());
        }
        if let system::Vulkan::Missing(why) = system::vulkan() {
            eprintln!("warning: {}", launch::Problem::NoVulkan(why).message());
        }
    }
    ctx.save()?;
    println!(
        "Preset: {}",
        ctx.cfg
            .preset
            .map(|p| p.label())
            .unwrap_or("the game's own choice")
    );
    Ok(())
}

fn do_artpack_import(ctx: &Ctx, zip: &Path) -> Result<(), String> {
    let z = artpack::inspect_zip(zip)?;
    let plan = artpack::install_plan(&z, &ctx.layout.artpacks());
    if !ctx.confirm(&plan) {
        return Ok(());
    }
    let mut last = 0;
    let dest = artpack::install(&z, &ctx.layout.artpacks(), &mut |done, total| {
        let pct = done * 100 / total.max(1);
        if pct >= last + 20 {
            println!("  {pct:3}%");
            last = pct;
        }
    })
    .map_err(|e| format!("install failed: {e}"))?;
    println!("Installed {}", dest.display());
    Ok(())
}

fn find_archive(ctx: &Ctx) -> Result<archive::Archive, String> {
    archive::find(ctx.cfg.archive_dir.as_deref()).ok_or_else(|| {
        "no offline archive found (make one with packaging/fetch-offline-archive.sh; \
         set it with `opend2k config --archive DIR`)"
            .to_string()
    })
}

fn archive_list(ctx: &Ctx) -> Result<(), String> {
    let a = find_archive(ctx)?;
    println!(
        "Offline archive {} (OpenD2K {})",
        a.dir.display(),
        a.version
    );
    if let Some(t) = &a.tarball {
        println!("  game release: {}", t.display());
    }
    for i in &a.items {
        let state = match (i.present(), i.installed_version(&ctx.layout)) {
            (false, _) => "not in the archive".to_string(),
            (true, None) => "not installed".to_string(),
            (true, Some(v)) if v == i.version => "installed".to_string(),
            (true, Some(v)) if v.is_empty() => "installed (version unknown)".to_string(),
            (true, Some(v)) => format!("installed {v}, archive has {}", i.version),
        };
        println!(
            "  {:<20} {:>5} MB{}  {}",
            i.name,
            i.size >> 20,
            if i.for3d { "  3D" } else { "    " },
            state
        );
    }
    Ok(())
}

fn archive_install(ctx: &Ctx, names: &[String], three_d: bool, all: bool) -> Result<(), String> {
    let a = find_archive(ctx)?;
    let mut items: Vec<&archive::Item> = Vec::new();
    for i in &a.items {
        if all && i.present() || three_d && i.for3d || names.contains(&i.name) {
            items.push(i);
        }
    }
    for n in names {
        if a.item(n).is_none() {
            return Err(format!("the archive has no pack named {n}"));
        }
    }
    if items.is_empty() {
        return Err("nothing chosen: give pack names, --3d or --all".into());
    }
    if let Some(m) = items.iter().find(|i| !i.present()) {
        return Err(format!(
            "{} is not in the archive ({})",
            m.name,
            m.zip.display()
        ));
    }
    let plan = archive::install_plan(&a, &items, &ctx.layout);
    if !ctx.confirm(&plan) {
        return Ok(());
    }
    for i in items {
        let mut last = (0u8, -1i32);
        let dest = archive::install(&a, i, &ctx.layout, &mut |p| {
            let (phase, f) = match p {
                archive::Progress::Checking(_, f) => (0u8, f),
                archive::Progress::Unpacking(_, f) => (1u8, f),
            };
            let pct = (f * 100.0) as i32;
            if (phase, pct / 25) != (last.0, last.1 / 25) {
                println!(
                    "  {} {}: {pct}%",
                    if phase == 0 { "checking" } else { "unpacking" },
                    i.name
                );
                last = (phase, pct);
            }
        })?;
        println!("Installed {} {} -> {}", i.name, i.version, dest.display());
    }
    Ok(())
}

fn do_launch(ctx: &Ctx, extra: &[String]) -> Result<ExitCode, String> {
    let d2k = ctx.d2k()?;
    for p in launch::check(&ctx.cfg, &ctx.layout) {
        if p.blocking() {
            return Err(p.message());
        }
        eprintln!("warning: {}", p.message());
    }
    let ini = ctx.layout.settings_ini();
    if !settings::is_offline(&ini) {
        println!("OpenD2K's update checks are still on; the launcher turns them off before the first start.");
        let plan = settings::offline_plan(&ini).map_err(|e| e.to_string())?;
        if !ctx.confirm(&plan) {
            return Err(
                "not started: settings.ini was not changed (use `opend2k offline`, or --yes)"
                    .into(),
            );
        }
        plan.apply_edits().map_err(|e| e.to_string())?;
    }
    let args = launch::args(&ctx.cfg, &ctx.layout, extra);
    let shown: Vec<String> = args.iter().map(|a| wl_core::plan::quote(a)).collect();
    println!("Starting {} {}", d2k.display(), shown.join(" "));
    let log = paths::launcher_log_dir().join("opend2k.log");
    let mut cmd = Command::new(&d2k);
    cmd.args(&args);
    let r =
        wl_core::process::run_logged(cmd, Some(&log), &mut |_| {}).map_err(|e| e.to_string())?;
    if r.success() {
        return Ok(ExitCode::SUCCESS);
    }
    eprintln!(
        "d2k exited with {}. Last {} lines (full log: {}):",
        r.status,
        r.tail.len(),
        log.display()
    );
    for l in &r.tail {
        eprintln!("  {l}");
    }
    Ok(ExitCode::from(
        r.status.code().unwrap_or(1).clamp(1, 255) as u8
    ))
}

fn run(yes: bool, cmd: D2k) -> Result<ExitCode, String> {
    let cfg_file = paths::launcher_config_file();
    let (cfg, cfg_ini) =
        Config::load(&cfg_file).map_err(|e| format!("cannot read {}: {e}", cfg_file.display()))?;
    let layout = Layout::new(cfg.user_dir.as_deref());
    let mut ctx = Ctx {
        yes,
        cfg,
        cfg_ini,
        cfg_file,
        layout,
    };
    match cmd {
        D2k::Status => status(&ctx),
        D2k::Identify { path } => println!("{}", source::classify(&path)?.describe()),
        D2k::Import { path, in_place } => do_import(&mut ctx, &path, in_place)?,
        D2k::Offline => do_offline(&ctx)?,
        D2k::Preset { preset } => do_preset(&mut ctx, &preset)?,
        D2k::Artpack {
            cmd: ArtpackCmd::Import { zip },
        } => do_artpack_import(&ctx, &zip)?,
        D2k::Artpack {
            cmd: ArtpackCmd::List,
        } => {
            for p in artpack::installed(&ctx.layout.artpacks()) {
                println!("{}{}", p.name, if p.three_d { " (3D)" } else { "" });
            }
        }
        D2k::Artpack {
            cmd: ArtpackCmd::Archive,
        } => archive_list(&ctx)?,
        D2k::Artpack {
            cmd:
                ArtpackCmd::InstallArchived {
                    names,
                    three_d,
                    all,
                },
        } => archive_install(&ctx, &names, three_d, all)?,
        D2k::Launch { extra } => return do_launch(&ctx, &extra),
        D2k::Config {
            binary,
            user_dir,
            archive,
        } => {
            if let Some(a) = archive {
                ctx.cfg.archive_dir = if a == "auto" {
                    None
                } else {
                    Some(PathBuf::from(a))
                };
            }
            if let Some(b) = binary {
                ctx.cfg.binary = Some(b);
            }
            if let Some(u) = user_dir {
                ctx.cfg.user_dir = if u == "default" {
                    None
                } else {
                    Some(PathBuf::from(u))
                };
            }
            ctx.save()?;
            println!("Saved {}", ctx.cfg_file.display());
        }
    }
    Ok(ExitCode::SUCCESS)
}

fn main() -> ExitCode {
    let cli = Cli::parse();
    let Game::OpenD2k { yes, cmd } = cli.game;
    match run(yes, cmd) {
        Ok(code) => code,
        Err(e) => {
            eprintln!("error: {e}");
            ExitCode::FAILURE
        }
    }
}
