"""User settings, persisted as JSON in ~/.config/bezel-builder/settings.json."""
from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

from . import paths

RESOLUTIONS = {"1080p": (1920, 1080), "1440p": (2560, 1440), "4k": (3840, 2160), "720p": (1280, 720),
               "800p": (1280, 800)}


@dataclass
class Settings:
    rom_root: str = ""                 # "" = auto-detect
    retroarch_root: str = ""           # "" = auto-detect
    duckstation_root: str = ""         # "" = auto-detect
    enable_retroarch: bool = True
    enable_duckstation: bool = True
    style: str = "theme"               # "theme" | "sa"
    fit_mode: str = "adaptive"         # "adaptive" | "exact"
    resolution: str = "auto"           # "auto" | key of RESOLUTIONS | "WxH"
    fallback: str = "system"           # "system" | "none": what to use when no game bezel matches
    min_fuzzy_score: int = 86          # below this a fuzzy candidate is rejected
    low_confidence_below: int = 92     # GUI "low confidence" filter threshold
    disabled_systems: list[str] = field(default_factory=list)       # not scanned at all
    no_bezel_systems: list[str] = field(default_factory=list)       # listed, but never get a bezel
    # Manual choices: game key -> {"type": "bezel"|"local"|"none", "key"/"path": ...}
    choices: dict[str, dict] = field(default_factory=dict)
    large_text: bool = False
    dolphin_4_3: bool = True           # Wii games with a bezel: turn off Wii widescreen so they fit the 4:3 art
    check_updates: bool = True         # look for a new AppImage release on startup
    last_seen_version: str = ""        # to say "Updated to X" once after an update
    # RetroArch cores to write for, per system; empty = every installed core for the system.
    core_filter: dict[str, list[str]] = field(default_factory=dict)

    # -- persistence
    @classmethod
    def path(cls) -> Path:
        return paths.config_dir() / "settings.json"

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        p = path or cls.path()
        try:
            raw = json.loads(p.read_text())
        except (OSError, ValueError):
            return cls()
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in raw.items() if k in known})

    def save(self, path: Path | None = None) -> None:
        p = paths.ensure_in_home(path or self.path())
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2, sort_keys=True))
        os.replace(tmp, p)

    # -- helpers
    def resolution_px(self, detected: tuple[int, int] | None = None) -> tuple[int, int]:
        r = self.resolution.lower()
        if r in RESOLUTIONS:
            return RESOLUTIONS[r]
        if "x" in r:
            try:
                w, h = (int(v) for v in r.split("x", 1))
                return (w, h)
            except ValueError:
                pass
        return detected or RESOLUTIONS["1080p"]
