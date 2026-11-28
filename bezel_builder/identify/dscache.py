"""Read DuckStation's ``cache/gamelist.cache`` (path -> serial), read-only.

Format (src/core/game_list.cpp, cache version 41): u32 signature 0x45434C48, u32 version,
then entries of: u8 type, u8 region, str path, str serial, str title, u64 hash,
s64 file_size, u64 uncompressed_size, u64 mtime, s8 disc_set_index, u8[16] achievements
hash. Strings are u32 length-prefixed. Any other version is ignored, never guessed.
"""
from __future__ import annotations

import struct
from pathlib import Path

SIGNATURE = 0x45434C48
SUPPORTED_VERSIONS = {41}
_TAIL = struct.Struct("<QqQQb16s")


def read(path: Path) -> dict[str, str]:
    try:
        data = Path(path).read_bytes()
    except OSError:
        return {}
    if len(data) < 8:
        return {}
    sig, ver = struct.unpack_from("<II", data, 0)
    if sig != SIGNATURE or ver not in SUPPORTED_VERSIONS:
        return {}
    pos = 8
    out: dict[str, str] = {}

    def rstr() -> str:
        nonlocal pos
        (n,) = struct.unpack_from("<I", data, pos)
        pos += 4
        if pos + n > len(data):
            raise ValueError("truncated")
        s = data[pos:pos + n].decode("utf-8", "replace")
        pos += n
        return s

    try:
        while pos < len(data):
            pos += 2  # type, region
            p = rstr()
            serial = rstr()
            rstr()  # title
            pos += _TAIL.size
            if pos > len(data):
                break
            if serial:
                out[p] = serial
    except (struct.error, ValueError):
        pass
    return out


def write(path: Path, entries: dict[str, str], version: int = 41) -> None:
    """Test helper: write a cache file in the same format."""
    buf = bytearray(struct.pack("<II", SIGNATURE, version))
    for p, serial in entries.items():
        buf += bytes([1, 0])
        for s in (p, serial, "title"):
            b = s.encode()
            buf += struct.pack("<I", len(b)) + b
        buf += _TAIL.pack(0, 0, 0, 0, -1, b"\0" * 16)
    Path(path).write_bytes(bytes(buf))
