#!/usr/bin/env python3
"""Regenerate the fake ROM tree and fake bezel set in tests/fixtures/.

The disc images are tiny but structurally real: ISO9660 with a SYSTEM.CNF, stored as
MODE2/2352 raw bins (with cue sheets), a 2048-byte .iso, a PSP-style .pbp, an .m3u
playlist and (if chdman is installed) a .chd. Bezel PNGs are 192x108 with a transparent
4:3-ish hole, mimicking the Bezel Project's 1920x1080 art at 1/10 scale.
"""
from __future__ import annotations

import shutil
import struct
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
ROMS = HERE / "roms"
BEZELS = HERE / "bezels"


# ------------------------------------------------------------------ ISO9660

def _dir_record(name: bytes, extent: int, size: int, is_dir: bool) -> bytes:
    rec = bytearray(33 + len(name) + (1 - len(name) % 2))
    rec[0] = len(rec)
    struct.pack_into("<I", rec, 2, extent)
    struct.pack_into(">I", rec, 6, extent)
    struct.pack_into("<I", rec, 10, size)
    struct.pack_into(">I", rec, 14, size)
    rec[25] = 2 if is_dir else 0
    struct.pack_into("<H", rec, 28, 1)
    struct.pack_into(">H", rec, 30, 1)
    rec[32] = len(name)
    rec[33:33 + len(name)] = name
    return bytes(rec)


def iso_sectors(system_cnf: bytes) -> list[bytes]:
    """20 sectors x 2048 bytes: PVD at 16, terminator at 17, root dir at 18, SYSTEM.CNF at 19."""
    sectors = [bytes(2048)] * 16
    pvd = bytearray(2048)
    pvd[0] = 1
    pvd[1:6] = b"CD001"
    pvd[6] = 1
    pvd[40:72] = b"FAKEDISC".ljust(32)
    struct.pack_into("<I", pvd, 80, 20)
    pvd[156:156 + 34] = _dir_record(b"\x00", 18, 2048, True)
    sectors.append(bytes(pvd))
    term = bytearray(2048)
    term[0] = 255
    term[1:6] = b"CD001"
    term[6] = 1
    sectors.append(bytes(term))
    root = (_dir_record(b"\x00", 18, 2048, True) + _dir_record(b"\x01", 18, 2048, True)
            + _dir_record(b"SYSTEM.CNF;1", 19, len(system_cnf), False))
    sectors.append(root.ljust(2048, b"\0"))
    sectors.append(system_cnf.ljust(2048, b"\0"))
    return sectors


def raw_mode2(sectors: list[bytes]) -> bytes:
    out = bytearray()
    for lba, data in enumerate(sectors):
        frame = lba + 150
        msf = bytes([int(str(v), 16) for v in (frame // 4500, (frame // 75) % 60, frame % 75)])
        out += b"\x00" + b"\xff" * 10 + b"\x00" + msf + b"\x02" + bytes(8) + data + bytes(280)
    return bytes(out)


def cnf(exe: str) -> bytes:
    return f"BOOT = cdrom:\\{exe};1\r\nTCB = 4\r\nEVENT = 10\r\nSTACK = 801FFF00\r\n".encode()


def write_bin_cue(folder: Path, stem: str, exe: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{stem}.bin").write_bytes(raw_mode2(iso_sectors(cnf(exe))))
    cue = folder / f"{stem}.cue"
    cue.write_text(f'FILE "{stem}.bin" BINARY\n  TRACK 01 MODE2/2352\n    INDEX 01 00:00:00\n')
    return cue


def write_pbp(path: Path, disc_id: str) -> None:
    keys = b"DISC_ID\0TITLE\0"
    keys += b"\0" * ((4 - len(keys) % 4) % 4)
    did = disc_id.encode() + b"\0"
    did_max = 16
    title = b"Fake Game\0"
    t_max = 128
    count = 2
    key_start = 20 + 16 * count
    data_start = key_start + len(keys)
    sfo = bytearray(b"\0PSF" + struct.pack("<IIII", 0x0101, key_start, data_start, count))
    sfo += struct.pack("<HHIII", 0, 0x0204, len(did), did_max, 0)
    sfo += struct.pack("<HHIII", 8, 0x0204, len(title), t_max, did_max)
    sfo += keys + did.ljust(did_max, b"\0") + title.ljust(t_max, b"\0")
    header = bytearray(b"\0PBP" + struct.pack("<I", 0x00010000))
    off = 40
    offsets = [off] + [off + len(sfo)] * 7
    header += struct.pack("<8I", *offsets)
    path.write_bytes(bytes(header) + bytes(sfo) + b"PSISOIMG0000" + bytes(64))


# ------------------------------------------------------------------ bezels

def bezel_png(path: Path, color: tuple[int, int, int], hole=(26, 2, 166, 106)) -> None:
    im = Image.new("RGBA", (192, 108), color + (255,))
    d = ImageDraw.Draw(im)
    d.rectangle((hole[0], hole[1], hole[2] - 1, hole[3] - 1), fill=(0, 0, 0, 0))
    d.text((3, 3), path.stem[:3], fill=(255, 255, 255, 255))
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)


PSX_BEZELS = ["Final Fantasy VII (USA) (Disc 1)", "Final Fantasy VII (USA) (Disc 2)",
              "Final Fantasy VII (Europe) (Disc 1)", "Crash Bandicoot (USA)", "Crash Bandicoot - Warped (USA)",
              "Spyro the Dragon (USA)", "Metal Gear Solid (USA) (Disc 1)", "Metal Gear Solid (USA) (Disc 2)",
              "Castlevania - Symphony of the Night (USA)", "Tony Hawk's Pro Skater 2 (USA)"]
SNES_BEZELS = ["Super Mario World (USA)", "Chrono Trigger (USA)", "Legend of Zelda, The - A Link to the Past (USA)",
               "Super Metroid (Japan, USA) (En,Ja)", "Donkey Kong Country (USA) (Rev 2)", "Donkey Kong Country (USA)",
               "Street Fighter II Turbo (USA)"]


def main() -> None:
    for d in (ROMS, BEZELS):
        if d.exists():
            shutil.rmtree(d)
    psx = ROMS / "psx"
    write_bin_cue(psx, "Final Fantasy VII (USA) (Disc 1)", "SCUS_941.63")
    write_bin_cue(psx, "Final Fantasy VII (USA) (Disc 2)", "SCUS_941.64")
    (psx / "Crash Bandicoot (USA).iso").write_bytes(b"".join(iso_sectors(cnf("SCUS_949.00"))))
    write_pbp(psx / "Spyro the Dragon.pbp", "SCUS94228")
    mgs = psx / ".hidden"
    write_bin_cue(mgs, "Metal Gear Solid (USA) (Disc 1)", "SLUS_005.94")
    write_bin_cue(mgs, "Metal Gear Solid (USA) (Disc 2)", "SLUS_007.76")
    (psx / "Metal Gear Solid (USA).m3u").write_text(
        ".hidden/Metal Gear Solid (USA) (Disc 1).cue\n.hidden/Metal Gear Solid (USA) (Disc 2).cue\n")
    write_bin_cue(psx, "Castlevania SOTN", "SLUS_000.67")
    write_bin_cue(psx, "My Homebrew Demo", "SLUS_999.99")
    if shutil.which("chdman"):
        tmp = HERE / "_tmp"
        cue = write_bin_cue(tmp, "Tony Hawk's Pro Skater 2 (USA)", "SLUS_011.08")
        subprocess.run(["chdman", "createcd", "-f", "-i", str(cue), "-o",
                        str(psx / "Tony Hawk's Pro Skater 2 (USA).chd")], check=True, capture_output=True)
        shutil.rmtree(tmp)
    (psx / "readme.txt").write_text("not a rom")
    (psx / "media").mkdir()
    (psx / "media" / "cover.png").write_bytes(b"x")

    snes = ROMS / "snes"
    snes.mkdir(parents=True)
    for n in ["Super Mario World (USA).sfc", "Legend of Zelda, The - A Link to the Past (USA).sfc",
              "Super Metroid (USA).smc", "Donkey Kong Country (USA) (Rev 2).sfc", "Street Fighter 2 Turbo.sfc",
              "Zzyzx Homebrew (World).sfc"]:
        (snes / n).write_bytes(b"\0" * 512)
    (snes / "Chrono Trigger (USA).zip").write_bytes(b"PK\x05\x06" + bytes(18))
    (snes / "systeminfo.txt").write_text("x")
    gba = ROMS / "gba"
    gba.mkdir()
    (gba / "Some GBA Game (USA).gba").write_bytes(b"\0" * 256)
    (ROMS / "unknownsystem").mkdir()
    (ROMS / "unknownsystem" / "game.xyz").write_bytes(b"x")

    for i, n in enumerate(PSX_BEZELS):
        bezel_png(BEZELS / "retroarch/overlay/GameBezels/PSX" / f"{n}.png", (40 + i * 20, 30, 90))
    for i, n in enumerate(SNES_BEZELS):
        bezel_png(BEZELS / "retroarch/overlay/GameBezels/SNES" / f"{n}.png", (30, 40 + i * 20, 90))
    bezel_png(BEZELS / "PSX/_system/Sony-PlayStation.png", (20, 20, 20), hole=(25, 1, 167, 107))
    print("fixtures written to", HERE)


if __name__ == "__main__":
    main()
