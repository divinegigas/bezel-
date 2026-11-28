"""Planned file operations shared by all writers."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class PlannedOp:
    path: Path
    kind: str                     # "ra-cfg" | "ini" | "overlay-cfg" | "image"
    game: str = ""                # game key
    emulator: str = ""            # "retroarch" | "duckstation" | "" (shared asset)
    values: dict[str, str | None] = field(default_factory=dict)  # ra-cfg / ini keys
    section: str = ""             # ini section
    text: str | None = None       # full content (overlay-cfg)
    src: Path | None = None       # source file (image)
    note: str = ""

    def describe(self) -> str:
        if self.kind == "image":
            return f"copy   {self.path}  <- {self.src}"
        if self.kind == "overlay-cfg":
            return f"write  {self.path}"
        what = f"[{self.section}] " if self.section else ""
        return f"set    {self.path}  {what}{len(self.values)} keys"


@dataclass
class WriteContext:
    """Everything a writer needs besides the game itself."""
    fit_mode: str = "adaptive"
    resolution: tuple[int, int] = (1920, 1080)
    resolution_known: bool = False     # set from settings / display detection, not the 1080p default

    @property
    def screen_aspect(self) -> float | None:
        return self.resolution[0] / self.resolution[1] if self.resolution_known else None
