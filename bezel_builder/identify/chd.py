"""CHD sector reading through libchdr (BSD-3), loaded with ctypes.

The AppImage ships ``bezel_builder/_native/libchdr.so``; a system ``libchdr.so`` is
used otherwise. When neither exists, :func:`available` is False and callers fall
back to DuckStation's game list cache or filename lookup.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import os
from pathlib import Path

from .iso9660 import SYNC

CHD_OPEN_READ = 1
CD_FRAME_SIZE = 2352 + 96  # sector + subcode, as stored in CD CHDs


class _ChdHeader(ctypes.Structure):
    # Mirrors struct _chd_header in libchdr/include/libchdr/chd.h
    _fields_ = [
        ("length", ctypes.c_uint32), ("version", ctypes.c_uint32), ("flags", ctypes.c_uint32),
        ("compression", ctypes.c_uint32 * 4), ("hunkbytes", ctypes.c_uint32),
        ("totalhunks", ctypes.c_uint32), ("logicalbytes", ctypes.c_uint64),
        ("metaoffset", ctypes.c_uint64), ("mapoffset", ctypes.c_uint64),
        ("md5", ctypes.c_uint8 * 16), ("parentmd5", ctypes.c_uint8 * 16),
        ("sha1", ctypes.c_uint8 * 20), ("rawsha1", ctypes.c_uint8 * 20),
        ("parentsha1", ctypes.c_uint8 * 20), ("unitbytes", ctypes.c_uint32),
        ("unitcount", ctypes.c_uint64), ("hunkcount", ctypes.c_uint32),
        ("mapentrybytes", ctypes.c_uint32), ("rawmap", ctypes.c_void_p),
        ("obsolete_cylinders", ctypes.c_uint32), ("obsolete_sectors", ctypes.c_uint32),
        ("obsolete_heads", ctypes.c_uint32), ("obsolete_hunksize", ctypes.c_uint32),
    ]


_lib = None
_lib_tried = False


def _candidates() -> list[str]:
    here = Path(__file__).resolve().parents[1] / "_native"
    c = [str(here / n) for n in ("libchdr.so", "libchdr.so.0")]
    if os.environ.get("BEZEL_BUILDER_LIBCHDR"):
        c.insert(0, os.environ["BEZEL_BUILDER_LIBCHDR"])
    found = ctypes.util.find_library("chdr")
    if found:
        c.append(found)
    c += ["libchdr.so", "libchdr.so.0"]
    return c


def _load():
    global _lib, _lib_tried
    if _lib_tried:
        return _lib
    _lib_tried = True
    for name in _candidates():
        try:
            lib = ctypes.CDLL(name)
        except OSError:
            continue
        lib.chd_open.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        lib.chd_open.restype = ctypes.c_int
        lib.chd_close.argtypes = [ctypes.c_void_p]
        lib.chd_close.restype = None
        lib.chd_get_header.argtypes = [ctypes.c_void_p]
        lib.chd_get_header.restype = ctypes.POINTER(_ChdHeader)
        lib.chd_read.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p]
        lib.chd_read.restype = ctypes.c_int
        _lib = lib
        break
    return _lib


def available() -> bool:
    return _load() is not None


class ChdError(RuntimeError):
    pass


class ChdSectorReader:
    def __init__(self, path: Path):
        lib = _load()
        if lib is None:
            raise ChdError("libchdr not available")
        self._lib = lib
        self._chd = ctypes.c_void_p()
        err = lib.chd_open(os.fsencode(str(path)), CHD_OPEN_READ, None, ctypes.byref(self._chd))
        if err != 0:
            raise ChdError(f"chd_open failed ({err}) for {path}")
        hdr = lib.chd_get_header(self._chd).contents
        self.hunkbytes = hdr.hunkbytes
        self.unitbytes = hdr.unitbytes or CD_FRAME_SIZE
        if self.unitbytes != CD_FRAME_SIZE:
            self.close()
            raise ChdError(f"not a CD image (unit size {self.unitbytes})")
        self.frames_per_hunk = self.hunkbytes // self.unitbytes
        self._buf = ctypes.create_string_buffer(self.hunkbytes)
        self._hunk = -1

    def _frame(self, lba: int) -> bytes:
        hunk, idx = divmod(lba, self.frames_per_hunk)
        if hunk != self._hunk:
            if self._lib.chd_read(self._chd, hunk, self._buf) != 0:
                raise ChdError(f"chd_read failed at hunk {hunk}")
            self._hunk = hunk
        off = idx * self.unitbytes
        return self._buf.raw[off:off + 2352]

    def read(self, lba: int) -> bytes:
        raw = self._frame(lba)
        # Raw tracks (MODE1/2352, MODE2/2352) keep the sync header; cooked tracks
        # (MODE1 2048 / MODE2_FORM1) store user data at the start of the frame.
        off = (16 if raw[15] == 1 else 24) if raw[:12] == SYNC else 0
        return raw[off:off + 2048]

    def close(self) -> None:
        if self._chd:
            self._lib.chd_close(self._chd)
            self._chd = ctypes.c_void_p()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
