"""DuckStation per-game border overlay writer (docs/RESEARCH.md section 3).

Writes ``[BorderOverlay]`` into ``<DataRoot>/gamesettings/<SERIAL>.ini`` (first disc's
serial for multi-disc sets), keeping any other per-game settings in that file intact.
"""
from __future__ import annotations

import re
from pathlib import Path

from .. import geometry
from ..paths import DuckStationPaths, read_ini_value
from .base import PlannedOp

SECTION = "BorderOverlay"


def sanitize_serial(serial: str) -> str:
    """Path::SanitizeFileName equivalent for serials (they're [A-Z0-9-] in practice)."""
    return re.sub(r'[\\/:*?"<>|]', "_", serial)


def values(image: Path, hole: geometry.Hole) -> dict[str, str | None]:
    v: dict[str, str | None] = {"PresetName": "Custom", "ImagePath": str(image)}
    v.update(geometry.duckstation_rect(hole))
    v["AlphaBlend"] = "false"
    v["DestinationAlphaBlend"] = "false"
    return v


def plan_game(ds: DuckStationPaths, serial: str, game_key: str, image: Path, hole: geometry.Hole) -> PlannedOp:
    path = ds.gamesettings_dir / f"{sanitize_serial(serial)}.ini"
    return PlannedOp(path, "ini", game_key, "duckstation", values=values(image, hole), section=SECTION,
                     note=serial)


def check_config(ds: DuckStationPaths) -> list[str]:
    warn = []
    v = read_ini_value(ds.settings_file, "Main", "ApplyGameSettings")
    if v and v.lower() == "false":
        warn.append("DuckStation has 'Apply Per-Game Settings' turned off; per-game borders won't load.")
    return warn
