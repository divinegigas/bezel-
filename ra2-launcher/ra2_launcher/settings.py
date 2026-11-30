"""Launcher settings, a small JSON file in ~/.local/share/RA2Launcher/launcher.json."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from . import paths


@dataclass
class Settings:
    game_store: str = ""        # where the imported game lives (default: RA2Launcher/game)
    source: str = ""            # where it was imported from (Steam folder, CD install, ...)
    last_mod: str = ""          # "" = Original
    engine: str = ""            # override: path to a vera20k binary or VERA20K AppImage
    hd_art_pending: str = ""    # "yes"/"no": HD art wish to write once VERA20K has created VERA.INI

    @staticmethod
    def file() -> Path:
        return paths.launcher_dir() / "launcher.json"

    @classmethod
    def load(cls) -> "Settings":
        try:
            raw = json.loads(cls.file().read_text())
        except (OSError, ValueError):
            return cls()
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in raw.items() if k in names and isinstance(v, str)})

    def save(self) -> None:
        f = self.file()
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(asdict(self), indent=2) + "\n")
        tmp.replace(f)

    @property
    def store(self) -> Path:
        return Path(self.game_store).expanduser() if self.game_store else paths.default_game_store()
