import os
import struct

import pytest

from ra2_launcher import steam_shortcut as ss

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _existing() -> bytes:
    """A shortcuts.vdf as Steam writes it, holding someone's other non-Steam game."""
    def s(k, v):
        return b"\x01" + k.encode() + b"\x00" + v.encode() + b"\x00"

    def i(k, v):
        return b"\x02" + k.encode() + b"\x00" + struct.pack("<i", v)
    entry = (i("appid", -1234567) + s("AppName", "Heroic") + s("Exe", '"/usr/bin/heroic"') +
             s("StartDir", '"/usr/bin/"') + i("LastPlayTime", 1700000000) +
             b"\x00tags\x00" + s("0", "Favorite") + b"\x08")
    return b"\x00shortcuts\x00" + b"\x000\x00" + entry + b"\x08" + b"\x08\x08"


@pytest.fixture
def steam_user(home, monkeypatch):
    root = home / ".local/share/Steam"
    (root / "userdata/0").mkdir(parents=True)
    cfg = root / "userdata/22222/config"
    cfg.mkdir(parents=True)
    (root / "userdata/11111/config").mkdir(parents=True)
    (root / "config").mkdir()
    (root / "config/loginusers.vdf").write_text(f'''"users" {{
      "{ss.STEAMID64_BASE + 11111}" {{ "PersonaName" "old" "MostRecent" "0" }}
      "{ss.STEAMID64_BASE + 22222}" {{ "PersonaName" "commander" "MostRecent" "1" }} }}''')
    (cfg / "shortcuts.vdf").write_bytes(_existing())
    monkeypatch.setenv("APPIMAGE", str(home / "Apps/RA2_Launcher-x86_64.AppImage"))
    (home / "Apps").mkdir()
    (home / "Apps/RA2_Launcher-x86_64.AppImage").write_bytes(b"x")
    return root


def test_binary_vdf_round_trip():
    data = ss.parse_binary_vdf(_existing())
    assert data["shortcuts"]["0"]["AppName"] == "Heroic" and data["shortcuts"]["0"]["appid"] == -1234567
    assert ss.dump_binary_vdf(data) == _existing()


def test_most_recent_account_first(steam_user):
    users = ss.find_users()
    assert [u.account_id for u in users] == ["22222", "11111"] and users[0].persona == "commander"


def test_add_then_update_keeps_other_games_and_id(steam_user):
    u = ss.find_users()[0]
    art = {k: b"\x89PNG-" + k.encode() for k in ss.ART_KINDS}
    r = ss.add_to_steam(u, "Red Alert 2 Remaster Project", art)
    assert not r.updated and r.backup and r.backup.read_bytes() == _existing()
    data = ss.parse_binary_vdf(u.shortcuts.read_bytes())["shortcuts"]
    assert data["0"]["AppName"] == "Heroic" and data["0"]["LastPlayTime"] == 1700000000
    e = data["1"]
    exe = f'"{steam_user.parent.parent.parent / "Apps/RA2_Launcher-x86_64.AppImage"}"'
    assert e["Exe"] == exe and e["LaunchOptions"] == "play --or-gui"
    assert e["appid"] < 0 and e["appid"] & 0xFFFFFFFF == r.app_id == ss.shortcut_id(exe, r.name)
    assert e["tags"] == {"0": ss.TAG}
    for name in (f"{r.app_id}p.png", f"{r.app_id}.png", f"{r.app_id}_hero.png", f"{r.app_id}_logo.png"):
        assert (u.grid / name).is_file()
    assert e["icon"] == str(u.grid / f"{r.app_id}_icon.png")
    # Again, with another name: same entry and id (play time and collections stay), no duplicate
    r2 = ss.add_to_steam(u, "RA2 HD", art)
    data = ss.parse_binary_vdf(u.shortcuts.read_bytes())["shortcuts"]
    assert r2.updated and r2.app_id == r.app_id and len(data) == 2 and data["1"]["AppName"] == "RA2 HD"


def test_fresh_steam_without_shortcuts_file(steam_user):
    u = ss.find_users()[1]
    r = ss.add_to_steam(u, "X", {})
    assert r.backup is None and list(ss.parse_binary_vdf(u.shortcuts.read_bytes())["shortcuts"]) == ["0"]


def test_cached_art_both_layouts(home):
    cache = home / ".local/share/Steam/appcache/librarycache"
    (cache / "2229850/abc123").mkdir(parents=True)
    (cache / "2229850/library_600x900.jpg").write_bytes(b"j")
    (cache / "2229850/abc123/logo.png").write_bytes(b"p")
    (cache / "2229850_library_hero.jpg").write_bytes(b"h")
    (cache / "2229850_header.jpg").write_bytes(b"w")
    found = ss.cached_art()
    assert {k: v.name for k, v in found.items()} == {
        "portrait": "library_600x900.jpg", "logo": "logo.png", "hero": "2229850_library_hero.jpg",
        "wide": "2229850_header.jpg"}


def test_artwork_sizes_and_steam_crop(tmp_path):
    pytest.importorskip("PySide6.QtGui")
    from PySide6.QtGui import QImage
    from ra2_launcher.gui import artwork
    artwork.ensure_app()
    big = QImage(1200, 1800, QImage.Format_RGB32)
    big.fill(0x336699)
    big.save(str(tmp_path / "p.jpg"))
    art, source = artwork.make_art("Red Alert 2 Remaster Project", {"portrait": tmp_path / "p.jpg"})
    assert source == {"portrait": "steam", "wide": "drawn", "hero": "drawn", "logo": "drawn", "icon": "drawn"}
    for kind, (w, h) in artwork.SIZES.items():
        img = QImage.fromData(art[kind])
        assert (img.width(), img.height()) == (w, h), kind
