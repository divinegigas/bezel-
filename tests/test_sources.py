from bezel_builder.sources import index as ix
from bezel_builder.sources.bezelproject import BezelProjectSource, LocalSource
from tests.conftest import FIX


def test_parse_tree_layouts():
    items = [
        ("retroarch/config/Beetle PSX HW/Game (USA).cfg", "a" * 40),
        ("retroarch/overlay/GameBezels/PSX/Game (USA).png", "b" * 40),
        ("retroarch/overlay/GameBezels/PSX/Game (USA).cfg", "c" * 40),
        ("retroarch/overlay/Sony-PlayStation.png", "d" * 40),
        ("retroarch/overlay/ArcadeBezels/sf2.png", "e" * 40),
        ("README.md", "f" * 40),
    ]
    idx = ix.parse_tree("bezelproject-PSX", "PSX", items)
    assert idx.games == {"Game (USA)": ("retroarch/overlay/GameBezels/PSX/Game (USA).png", "b" * 12),
                         "sf2": ("retroarch/overlay/ArcadeBezels/sf2.png", "e" * 12)}
    assert idx.system_pngs == [("retroarch/overlay/Sony-PlayStation.png", "d" * 12)]


def test_index_roundtrip(tmp_path):
    idx = ix.parse_tree("r", "S", [("retroarch/overlay/GameBezels/S/A.png", "1" * 40)], commit="abc")
    p = ix.save_index(idx, tmp_path)
    back = ix.load_index_file(p)
    assert back.games == idx.games and back.commit == "abc"


def test_bundled_index_present():
    """The release ships real Bezel Project indexes (built by tools/build_index.py)."""
    src = BezelProjectSource("theme", cache_root=FIX / "nonexistent-cache", offline=True)
    psx = src.entries("PSX")
    assert len(psx) > 8000
    assert any(e.name == "Final Fantasy VII (USA) (Disc 1)" for e in psx)
    assert src.system_fallbacks("PSX")[0].name == "Sony-PlayStation"
    assert src.system_fallbacks("MAME")[0].name.endswith("Horizontal")
    # many games share artwork (mostly multi-disc sets): blob ids de-duplicate downloads
    assert len({e.blob for e in psx}) < 0.6 * len(psx)


def test_offline_fetch_of_uncached_raises(tmp_path):
    import pytest
    from bezel_builder.net import DownloadError
    src = BezelProjectSource("theme", cache_root=tmp_path, offline=True)
    e = src.entries("PSX")[0]
    with pytest.raises(DownloadError):
        src.fetch(e)


def test_local_source():
    src = LocalSource(FIX / "bezels")
    assert src.has_system("PSX") and not src.has_system("GBA")
    names = {e.name for e in src.entries("SNES")}
    assert "Super Mario World (USA)" in names
    assert [e.name for e in src.system_fallbacks("PSX")] == ["Sony-PlayStation"]
