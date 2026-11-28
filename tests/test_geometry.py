import pytest
from PIL import Image, ImageDraw

from bezel_builder import geometry as g


def bezel(w=1920, h=1080, box=(259, 20, 1660, 1060), rounded=True):
    im = Image.new("RGBA", (w, h), (50, 50, 50, 255))
    d = ImageDraw.Draw(im)
    if rounded:
        d.rounded_rectangle((box[0], box[1], box[2] - 1, box[3] - 1), radius=60, fill=(0, 0, 0, 0))
    else:
        d.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=(0, 0, 0, 0))
    return im


def test_detect_hole_ff7_like():
    h = g.detect_hole(bezel())
    assert (h.x0, h.y0, h.x1, h.y1) == (259, 20, 1660, 1060) and h.detected


def test_detect_hole_handheld_full_height():
    h = g.detect_hole(bezel(box=(163, 0, 1757, 1080), rounded=False))
    assert (h.x0, h.y0, h.x1, h.y1) == (163, 0, 1757, 1080)


def test_detect_hole_opaque_falls_back_to_4_3():
    h = g.detect_hole(Image.new("RGBA", (1920, 1080), (1, 2, 3, 255)))
    assert not h.detected and (h.x0, h.x1, h.y0, h.y1) == (240, 1680, 0, 1080)


def test_adaptive_maps_hole_onto_full_height_game():
    h = g.Hole(1920, 1080, 259, 20, 1660, 1060)
    v = g.retroarch_adaptive(h)
    s = float(v["input_overlay_scale_landscape"])
    assert v["aspect_ratio_index"] == "20"
    assert abs(s - 1080 / 1040) < 1e-6
    game, ov = g.game_rect_on_screen(h, "adaptive", (1920, 1080))
    # The hole's edges, after RetroArch's centre scaling + offset, land on the game's edges.
    dx = float(v["input_overlay_x_offset_landscape"]) * 1920
    dy = -float(v["input_overlay_y_offset_landscape"]) * 1080
    left = 960 + (h.x0 - 960) * s + dx
    right = 960 + (h.x1 - 960) * s + dx
    top = 540 + (h.y0 - 540) * s + dy
    bottom = 540 + (h.y1 - 540) * s + dy
    gx, gy, gw, gh = game
    assert abs(left - gx) < 1 and abs(right - (gx + gw)) < 1
    assert abs(top - 0) < 1 and abs(bottom - 1080) < 1


def test_adaptive_off_centre_hole():
    h = g.Hole(1920, 1080, 400, 100, 1600, 1000)   # hole shifted right and down
    v = g.retroarch_adaptive(h)
    s = float(v["input_overlay_scale_landscape"])
    dx = float(v["input_overlay_x_offset_landscape"]) * 1920
    dy = -float(v["input_overlay_y_offset_landscape"]) * 1080
    cx = 960 + ((h.x0 + h.x1) / 2 - 960) * s + dx
    cy = 540 + ((h.y0 + h.y1) / 2 - 540) * s + dy
    assert abs(cx - 960) < 0.5 and abs(cy - 540) < 0.5


def test_exact_scales_with_resolution():
    h = g.Hole(1920, 1080, 259, 20, 1660, 1060)
    v = g.retroarch_exact(h, (3840, 2160))
    assert v["aspect_ratio_index"] == "23"
    assert (v["custom_viewport_x"], v["custom_viewport_y"], v["custom_viewport_width"],
            v["custom_viewport_height"]) == ("518", "40", "2802", "2080")
    assert g.retroarch_exact(h, (1920, 1080))["custom_viewport_width"] == "1401"


def test_duckstation_rect():
    h = g.Hole(1920, 1080, 259, 20, 1660, 1060)
    assert g.duckstation_rect(h) == {"DisplayStartX": "259", "DisplayStartY": "20",
                                     "DisplayEndX": "1660", "DisplayEndY": "1060"}


def test_hole_cache(tmp_path):
    p = tmp_path / "b.png"
    bezel().save(p)
    c = g.HoleCache(tmp_path / "holes.json")
    h1 = c.get(p)
    c.save()
    assert g.HoleCache(tmp_path / "holes.json").get(p) == h1


@pytest.mark.parametrize("screen", [(1280, 800), (2560, 1080), (1920, 1080)])
def test_adaptive_non_16_9_screens_keep_alignment(screen):
    """16:10 (Steam Deck) and ultrawide: the hole still lands exactly on the game image."""
    h = g.Hole(1920, 1080, 259, 20, 1660, 1060)
    sw, sh = screen
    v = g.retroarch_adaptive(h, sw / sh)
    s = float(v["input_overlay_scale_landscape"])
    a = float(v["input_overlay_aspect_adjust_landscape"])
    xs = s * (a + 1) if a >= 0 else s / (1 - a)       # RetroArch's landscape x_scale
    dx = float(v["input_overlay_x_offset_landscape"]) * sw
    # full-screen overlay: image x maps to screen x = sw/2 + (x/img_w - 0.5) * sw * xs + dx
    left = sw / 2 + (h.x0 / h.img_w - 0.5) * sw * xs + dx
    right = sw / 2 + (h.x1 / h.img_w - 0.5) * sw * xs + dx
    gw = sh * float(v["video_aspect_ratio"])
    assert abs(left - (sw - gw) / 2) < 1 and abs(right - (sw + gw) / 2) < 1
    # bezel keeps its proportions: on-screen overlay aspect == art aspect
    assert abs((sw * xs) / (sh * s) - 1920 / 1080) < 1e-3
