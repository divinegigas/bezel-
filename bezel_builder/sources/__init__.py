"""Bezel sources. A source knows which bezels exist for a system and can fetch them."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class BezelEntry:
    """One bezel image a source can provide."""
    source: str          # source id, e.g. "theme", "sa", "local"
    system: str          # Bezel Project system name, e.g. "PSX"
    name: str            # game name (file stem), e.g. "Final Fantasy VII (USA) (Disc 1)"
    path: str            # source-relative path (repo path or local file path)
    blob: str = ""       # content id for de-duplication (git blob prefix), may be ""
    is_system: bool = False  # system-level fallback bezel

    @property
    def key(self) -> str:
        return f"{self.source}:{self.path}"


class BezelSource(Protocol):
    id: str
    label: str

    def entries(self, system: str) -> list[BezelEntry]: ...
    def system_fallbacks(self, system: str) -> list[BezelEntry]: ...
    def fetch(self, entry: BezelEntry) -> Path: ...
    def cached_path(self, entry: BezelEntry) -> Path | None: ...
