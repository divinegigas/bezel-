"""What the CLI and GUI share: the launcher's current state and its few actions."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import engine as engine_mod
from . import gamefiles, mods, paths, steam, veraconfig, veraini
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


def hd_art(settings: Settings) -> bool:
    """HD art on? (VERA.INI, or the pending wish before VERA.INI exists.)"""
    if settings.hd_art_pending:
        return settings.hd_art_pending == "yes"
    return bool(veraini.get_hd_art())


def set_hd_art(settings: Settings, on: bool) -> bool:
    """Switch HD art. True if written to VERA.INI now, False if saved for after the game's first start."""
    if veraini.set_hd_art(on):
        settings.hd_art_pending = ""
        settings.save()
        return True
    settings.hd_art_pending = "yes" if on else "no"
    settings.save()
    return False


def apply_pending(settings: Settings) -> bool:
    """Write a remembered HD art wish once VERA.INI exists. True if something was written."""
    if settings.hd_art_pending and veraini.set_hd_art(settings.hd_art_pending == "yes"):
        settings.hd_art_pending = ""
        settings.save()
        return True
    return False


def mod_arg(name: str) -> str | None:
    """'' or 'Original' -> None (``--no-mod``)."""
    return None if not name or name == "Original" else name


__all__ = ["Status", "status", "find_sources", "import_game", "link_config", "mod_arg", "hd_art", "set_hd_art", "apply_pending", "paths"]
