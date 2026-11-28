"""Minimal ISO9660 reading on top of a sector reader, enough to read SYSTEM.CNF."""
from __future__ import annotations

import struct
from pathlib import Path
from typing import Protocol

SYNC = b"\x00" + b"\xff" * 10 + b"\x00"


class SectorReader(Protocol):
    def read(self, lba: int) -> bytes:
        """Return the 2048 bytes of user data for logical sector ``lba``."""
        ...


def user_data_offset(raw_sector: bytes) -> int:
    """Offset of user data inside a raw 2352-byte sector (MODE1 = 16, MODE2 = 24)."""
    if raw_sector[:12] == SYNC:
        mode = raw_sector[15]
        return 16 if mode == 1 else 24
    return 24  # PS1 discs are MODE2; best guess without a sync header


class FileSectorReader:
    """A plain image file: .iso (2048/sector) or raw .bin/.img (2352/sector)."""

    def __init__(self, path: Path, sector_size: int | None = None, data_offset: int | None = None,
                 start_byte: int = 0):
        self.path = Path(path)
        self.fh = open(self.path, "rb")
        self.start = start_byte
        if sector_size is None:
            head = self.fh.read(16)
            self.fh.seek(0)
            if head[:12] == SYNC:
                sector_size = 2352
            else:
                size = self.path.stat().st_size
                sector_size = 2352 if size % 2352 == 0 and size % 2048 != 0 else 2048
        self.sector_size = sector_size
        if data_offset is None:
            if sector_size == 2048:
                data_offset = 0
            else:
                self.fh.seek(self.start + 16 * sector_size)
                data_offset = user_data_offset(self.fh.read(sector_size))
        self.data_offset = data_offset

    def read(self, lba: int) -> bytes:
        self.fh.seek(self.start + lba * self.sector_size + self.data_offset)
        data = self.fh.read(2048)
        if len(data) < 2048:
            raise EOFError(f"sector {lba} beyond end of {self.path.name}")
        return data

    def close(self) -> None:
        self.fh.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _dir_records(data: bytes):
    i = 0
    while i < len(data):
        ln = data[i]
        if ln == 0:
            # Records do not cross sector boundaries; skip to next sector.
            i = (i // 2048 + 1) * 2048
            continue
        rec = data[i:i + ln]
        if len(rec) < 34:
            break
        extent, size = struct.unpack_from("<I", rec, 2)[0], struct.unpack_from("<I", rec, 10)[0]
        flags = rec[25]
        nlen = rec[32]
        name = rec[33:33 + nlen]
        yield name, extent, size, flags
        i += ln


def read_file(reader: SectorReader, name: str, max_size: int = 64 * 1024) -> bytes | None:
    """Read a file from the ISO9660 root directory (case-insensitive, version suffix ignored)."""
    pvd = reader.read(16)
    if pvd[1:6] != b"CD001":
        return None
    root = pvd[156:156 + 34]
    extent = struct.unpack_from("<I", root, 2)[0]
    size = struct.unpack_from("<I", root, 10)[0]
    nsect = max(1, (min(size, 64 * 2048) + 2047) // 2048)
    data = b"".join(reader.read(extent + k) for k in range(nsect))
    want = name.upper()
    for raw, ext, fsize, flags in _dir_records(data):
        if flags & 2 or raw in (b"\x00", b"\x01"):
            continue
        n = raw.decode("ascii", "replace").upper().split(";", 1)[0].rstrip(".")
        if n == want:
            fsize = min(fsize, max_size)
            nsect = (fsize + 2047) // 2048
            blob = b"".join(reader.read(ext + k) for k in range(nsect))
            return blob[:fsize]
    return None
