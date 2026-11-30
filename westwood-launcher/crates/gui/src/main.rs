//! The launcher's window (milestone 2). One game for now; the RA2 profile adds a game picker.

mod app;
mod jobs;
mod theme;

fn main() -> eframe::Result<()> {
    // `westwood-launcher-gui FILE`: import FILE (open-with / the .desktop file's %f).
    let open = std::env::args_os()
        .nth(1)
        .filter(|a| !a.is_empty())
        .map(std::path::PathBuf::from);
    let options = eframe::NativeOptions {
        viewport: eframe::egui::ViewportBuilder::default()
            .with_title("OpenD2K Launcher")
            .with_app_id("westwood-launcher")
            .with_inner_size([860.0, 640.0])
            .with_min_inner_size([640.0, 480.0])
            .with_icon(std::sync::Arc::new(
                eframe::icon_data::from_png_bytes(include_bytes!("../assets/icon.png"))
                    .expect("icon.png"),
            )),
        ..Default::default()
    };
    eframe::run_native(
        "OpenD2K Launcher",
        options,
        Box::new(move |cc| {
            theme::apply(&cc.egui_ctx);
            Ok(Box::new(app::App::new(open)))
        }),
    )
}
