import os
import stat
from pathlib import Path

import pytest


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A throwaway HOME with a native Steam library holding app 2229850 and a second library on 'another drive'."""
    h = tmp_path / "home"
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.delenv("APPDIR", raising=False)
    steam = h / ".local/share/Steam"
    (steam / "steamapps").mkdir(parents=True)
    lib2 = tmp_path / "drive2/SteamLibrary"
    (lib2 / "steamapps").mkdir(parents=True)
    (steam / "steamapps/libraryfolders.vdf").write_text(f'''"libraryfolders"
{{
    "0"
    {{
        "path"      "{steam}"
        "apps" {{ "228980" "0" }}
    }}
    "1"
    {{
        "path"      "{lib2}"   // comment
        "apps" {{ "2229850" "123" }}
    }}
}}
''')
    (lib2 / "steamapps/appmanifest_2229850.acf").write_text('''"AppState"
{
    "appid"     "2229850"
    "name"      "Command & Conquer™ Red Alert™ 2 and Yuri’s Revenge™"
    "installdir"        "Command & Conquer Red Alert II"
}
''')
    game = lib2 / "steamapps/common/Command & Conquer Red Alert II"
    game.mkdir(parents=True)
    for n, size in (("RA2.MIX", 3000), ("ra2md.mix", 2000), ("language.mix", 500), ("gamemd.exe", 100),
                    ("steam_api.dll", 10), ("RA2MD.INI", 20)):
        (game / n).write_bytes(os.urandom(size))
    (game / "Movies").mkdir()
    (game / "Movies/intro.bik").write_bytes(b"x" * 64)
    return h


@pytest.fixture
def steam_game(home, tmp_path):
    return tmp_path / "drive2/SteamLibrary/steamapps/common/Command & Conquer Red Alert II"


@pytest.fixture
def fake_engine(tmp_path):
    """A stand-in vera20k that records its arguments, cwd and APPIMAGE, and exits with $FAKE_EXIT."""
    exe = tmp_path / "engine/usr/bin/vera20k"
    exe.parent.mkdir(parents=True)
    exe.write_text('#!/bin/sh\necho "args: $*"\necho "cwd: $(pwd)"\necho "appimage: ${APPIMAGE:-unset}"\n'
                   'echo "appdir: ${APPDIR:-unset}"\nexit ${FAKE_EXIT:-0}\n')
    exe.chmod(exe.stat().st_mode | stat.S_IXUSR)
    (tmp_path / "engine/VERSION").write_text("0.4.3\n")
    return exe
