//! The launcher's look: Arrakis at dusk. Dark warm browns, sand-coloured text, spice-orange
//! accents, and the Play font OpenD2K itself uses (SIL OFL, assets/fonts).

use eframe::egui::{
    self, Color32, CornerRadius, FontData, FontDefinitions, FontFamily, FontId, Margin, RichText,
    Stroke, TextStyle,
};
use std::sync::Arc;

pub const BG: Color32 = Color32::from_rgb(0x16, 0x12, 0x0f);
pub const PANEL: Color32 = Color32::from_rgb(0x1e, 0x18, 0x13);
pub const CARD: Color32 = Color32::from_rgb(0x27, 0x1f, 0x18);
pub const WIDGET: Color32 = Color32::from_rgb(0x36, 0x2b, 0x21);
pub const WIDGET_HOVER: Color32 = Color32::from_rgb(0x48, 0x39, 0x2b);
pub const STROKE: Color32 = Color32::from_rgb(0x4a, 0x3b, 0x2c);
pub const SPICE: Color32 = Color32::from_rgb(0xe3, 0x8b, 0x2d);
pub const SPICE_HOVER: Color32 = Color32::from_rgb(0xf3, 0xa2, 0x45);
pub const SAND: Color32 = Color32::from_rgb(0xee, 0xe2, 0xca);
pub const DUNE: Color32 = Color32::from_rgb(0xa8, 0x96, 0x7a);
pub const OK: Color32 = Color32::from_rgb(0xa4, 0xcf, 0x74);
pub const WARN: Color32 = Color32::from_rgb(0xf0, 0xb5, 0x4c);
pub const ERR: Color32 = Color32::from_rgb(0xec, 0x6f, 0x55);
pub const INK: Color32 = Color32::from_rgb(0x1a, 0x12, 0x08);

pub const BOLD: &str = "play-bold";

pub fn bold() -> FontFamily {
    FontFamily::Name(BOLD.into())
}

pub fn apply(ctx: &egui::Context) {
    let mut fonts = FontDefinitions::default();
    fonts.font_data.insert(
        "play".into(),
        Arc::new(FontData::from_static(include_bytes!(
            "../assets/fonts/Play-Regular.ttf"
        ))),
    );
    fonts.font_data.insert(
        BOLD.into(),
        Arc::new(FontData::from_static(include_bytes!(
            "../assets/fonts/Play-Bold.ttf"
        ))),
    );
    // Play first; egui's own fonts stay behind it for symbols Play lacks (arrows, ▶, ✔).
    let fallback = fonts
        .families
        .get(&FontFamily::Proportional)
        .cloned()
        .unwrap_or_default();
    fonts
        .families
        .get_mut(&FontFamily::Proportional)
        .unwrap()
        .insert(0, "play".into());
    let mut b = vec![BOLD.to_string()];
    b.extend(fallback);
    fonts.families.insert(bold(), b);
    ctx.set_fonts(fonts);

    ctx.set_theme(egui::Theme::Dark);
    let mut v = egui::Visuals::dark();
    v.override_text_color = Some(SAND);
    v.weak_text_color = Some(DUNE);
    v.panel_fill = PANEL;
    v.window_fill = CARD;
    v.window_stroke = Stroke::new(1.0, STROKE);
    v.window_corner_radius = CornerRadius::same(10);
    v.extreme_bg_color = BG;
    v.faint_bg_color = Color32::from_rgb(0x2d, 0x24, 0x1c);
    v.code_bg_color = BG;
    v.warn_fg_color = WARN;
    v.error_fg_color = ERR;
    v.hyperlink_color = SPICE_HOVER;
    v.selection.bg_fill = SPICE.gamma_multiply(0.55);
    v.selection.stroke = Stroke::new(1.0, SPICE_HOVER);
    let r = CornerRadius::same(6);
    let w = &mut v.widgets;
    w.noninteractive.bg_fill = CARD;
    w.noninteractive.bg_stroke = Stroke::new(1.0, STROKE);
    w.noninteractive.fg_stroke = Stroke::new(1.0, SAND);
    for (s, fill) in [
        (&mut w.inactive, WIDGET),
        (&mut w.hovered, WIDGET_HOVER),
        (&mut w.active, SPICE),
        (&mut w.open, WIDGET_HOVER),
    ] {
        s.bg_fill = fill;
        s.weak_bg_fill = fill;
        s.corner_radius = r;
    }
    w.inactive.fg_stroke = Stroke::new(1.0, SAND);
    w.hovered.fg_stroke = Stroke::new(1.5, Color32::WHITE);
    w.hovered.bg_stroke = Stroke::new(1.0, SPICE);
    w.active.fg_stroke = Stroke::new(1.5, INK);
    ctx.set_visuals_of(egui::Theme::Dark, v);

    ctx.all_styles_mut(|s| {
        s.spacing.item_spacing = egui::vec2(8.0, 7.0);
        s.spacing.button_padding = egui::vec2(12.0, 5.0);
        s.spacing.interact_size.y = 26.0;
        s.text_styles = [
            (TextStyle::Heading, FontId::new(24.0, bold())),
            (TextStyle::Body, FontId::new(15.5, FontFamily::Proportional)),
            (
                TextStyle::Button,
                FontId::new(15.5, FontFamily::Proportional),
            ),
            (
                TextStyle::Small,
                FontId::new(12.5, FontFamily::Proportional),
            ),
            (
                TextStyle::Monospace,
                FontId::new(13.0, FontFamily::Monospace),
            ),
        ]
        .into();
    });
}

/// A section card: a titled, rounded panel.
pub fn card<R>(ui: &mut egui::Ui, title: &str, add: impl FnOnce(&mut egui::Ui) -> R) -> R {
    egui::Frame::NONE
        .fill(CARD)
        .stroke(Stroke::new(1.0, STROKE))
        .corner_radius(CornerRadius::same(10))
        .inner_margin(Margin::symmetric(16, 12))
        .show(ui, |ui| {
            ui.set_width(ui.available_width());
            ui.label(
                RichText::new(title.to_uppercase())
                    .family(bold())
                    .size(13.5)
                    .color(SPICE)
                    .extra_letter_spacing(1.5),
            );
            ui.add_space(4.0);
            add(ui)
        })
        .inner
}

/// The main call to action: spice-filled, dark text.
pub fn primary(text: impl Into<String>, size: f32) -> egui::Button<'static> {
    egui::Button::new(
        RichText::new(text.into())
            .family(bold())
            .size(size)
            .color(INK),
    )
    .fill(SPICE)
    .corner_radius(CornerRadius::same(8))
}

pub fn weak(text: impl Into<String>) -> RichText {
    RichText::new(text.into()).color(DUNE)
}
