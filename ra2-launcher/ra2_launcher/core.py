"""What the CLI and GUI share: the launcher's current state and its few actions."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import engine as engine_mod
from . import gamefiles, mods, paths, steam, veraconfig
from .settings import Settings


@dataclass
class Status:
    store: Path
    game: gamefiles.Check
    vera_ra2_dir: str | None
    engine: engine_mod.Engine | None
    mods: list[str]

    @property
    def game_ok(self) -> bool:
        return self.game.ok

    @property
    def config_ok(self) -> bool:
        return self.vera_ra2_dir is not None and Path(self.vera_ra2_dir) == self.store


def status(settings: Settings) -> Status:
    store = settings.store
    return Status(store, gamefiles.check(store, measure=False), veraconfig.current_ra2_dir(),
                  engine_mod.find(settings.engine), mods.list_mods())


def find_sources() -> list[Path]:
    """Candidate game folders to import from: every Steam library holding app 2229850."""
    return [i.folder for i in steam.find_installs()]


def import_game(settings: Settings, source: Path, progress=None) -> gamefiles.Check:
    """Copy ``source`` into the store, then point VERA20K's config.toml at the store."""
    result = gamefiles.copy_game(source, settings.store, progress)
    settings.source = str(source)
    settings.save()
    veraconfig.write_ra2_dir(settings.store)
    return result


def link_config(settings: Settings) -> Path | None:
    return veraconfig.write_ra2_dir(settings.store)


def mod_arg(name: str) -> str | None:
    """'' or 'Original' -> None (``--no-mod``)."""
    return None if not name or name == "Original" else name


__all__ = ["Status", "status", "find_sources", "import_game", "link_config", "mod_arg", "paths"]
