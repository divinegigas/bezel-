"""Where things live. Mirrors VERA20K's own rules (it honours XDG_DATA_HOME)."""
from __future__ import annotations

import os
from pathlib import Path

STEAM_APP_ID = "2229850"
VERA_DIR_NAME = "VERA20k"           # VERA20K's data folder name (sic: lower-case k)


def _home() -> Path:
    return Path(os.environ.get("HOME") or Path.home())


def data_home() -> Path:
    """$XDG_DATA_HOME if absolute, else ~/.local/share (same rule as VERA20K's config.rs)."""
    xdg = os.environ.get("XDG_DATA_HOME")
    if xdg and Path(xdg).is_absolute():
        return Path(xdg)
    return _home() / ".local/share"


def launcher_dir() -> Path:
    return data_home() / "RA2Launcher"


def default_game_store() -> Path:
    return launcher_dir() / "game"


def vera_dir() -> Path:
    return data_home() / VERA_DIR_NAME


def vera_config() -> Path:
    return vera_dir() / "config.toml"


def mods_dir() -> Path:
    return vera_dir() / "Mods"


def logs_dir() -> Path:
    return launcher_dir() / "logs"
