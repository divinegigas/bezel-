from bezel_builder import matcher as m
from bezel_builder.sources import BezelEntry


def idx(names, fallbacks=("Sony-PlayStation",)):
    es = [BezelEntry("theme", "PSX", n, f"g/{n}.png") for n in names]
    fb = [BezelEntry("theme", "PSX", n, f"{n}.png", is_system=True) for n in fallbacks]
    return m.SystemIndex(es, fb)


NAMES = [
    "Final Fantasy VII (USA) (Disc 1)", "Final Fantasy VII (USA) (Disc 2)", "Final Fantasy VII (Europe) (Disc 1)",
    "Final Fantasy VII (Spain) (Disc 1)", "Final Fantasy VIII (USA) (Disc 1)", "Final Fantasy IX (USA) (Disc 1)",
    "Crash Bandicoot (USA)", "Crash Bandicoot - Warped (USA)", "Legend of Zelda, The - A Link to the Past (USA)",
    "Donkey Kong Country (USA)", "Donkey Kong Country (USA) (Rev 2)", "Donkey Kong Country (USA) (Beta)",
    "Tony Hawk's Pro Skater 2 (USA)", "Castlevania - Symphony of the Night (USA)",
    "Street Fighter II Turbo (USA)", "Super Metroid (Japan, USA) (En,Ja)",
]


def test_normalize():
    assert m.normalize("Legend of Zelda, The - A Link to the Past (USA)") == "the legend of zelda a link to the past"
    assert m.normalize("Final Fantasy VII (USA) (Disc 1)") == m.normalize("final fantasy 7")
    assert m.normalize("Tony Hawk's Pro Skater 2") == "tony hawks pro skater 2"
    assert m.normalize("Sonic & Knuckles [!]") == "sonic and knuckles"


def test_tags():
    t = m.parse_tags("Final Fantasy VII (Europe) (Disc 2) (Rev 1) (Beta)")
    assert t.disc == 2 and "eu" in t.regions and t.rev == "rev 1" and "beta" in t.flags


def test_exact():
    r = m.match_title("Crash Bandicoot (USA)", idx(NAMES))
    assert r.status == m.EXACT and r.score == 100 and r.entry.name == "Crash Bandicoot (USA)"
    assert r.category == "exact"


def test_exact_is_case_insensitive():
    assert m.match_title("crash bandicoot (usa)", idx(NAMES)).status == m.EXACT


def test_normalized_prefers_region_disc_and_clean_dumps():
    i = idx(NAMES)
    r = m.match_title("Final Fantasy VII (Europe) (Disc 1) (v1.1)", i)
    assert r.status == m.NORMALIZED and r.entry.name == "Final Fantasy VII (Europe) (Disc 1)"
    r = m.match_title("Final Fantasy VII (USA) (Disc 2) (Rev 1)", i)
    assert r.entry.name == "Final Fantasy VII (USA) (Disc 2)"
    r = m.match_title("Donkey Kong Country (USA) (Rev 2) [b]", i)
    assert r.entry.name == "Donkey Kong Country (USA) (Rev 2)"
    r = m.match_title("Donkey Kong Country", i)
    assert r.entry.name in ("Donkey Kong Country (USA)", "Donkey Kong Country (USA) (Rev 2)")
    assert "Beta" not in r.entry.name


def test_article_and_roman_numerals():
    i = idx(NAMES)
    assert m.match_title("The Legend of Zelda - A Link to the Past", i).entry.name.startswith("Legend of Zelda, The")
    assert m.match_title("Final Fantasy 7", i).entry.name == "Final Fantasy VII (USA) (Disc 1)"
    assert m.match_title("Street Fighter 2 Turbo", i).entry.name == "Street Fighter II Turbo (USA)"


def test_fuzzy_has_confidence_and_doesnt_confuse_sequels():
    i = idx(NAMES)
    r = m.match_title("Tony Hawks Pro Skater II", i)
    assert r.entry.name == "Tony Hawk's Pro Skater 2 (USA)"
    r = m.match_title("Final Fantasy VIII (USA) (Disc 1)", i)
    assert r.entry.name == "Final Fantasy VIII (USA) (Disc 1)"
    r = m.match_title("Crash Bandicot (USA)", i)  # typo
    assert r.status == m.FUZZY and 86 <= r.score < 100 and r.entry.name == "Crash Bandicoot (USA)"


def test_serial_name_beats_bad_filename():
    r = m.match_title("Castlevania SOTN", idx(NAMES), serial_name="Castlevania - Symphony of the Night (USA)")
    assert r.status == m.SERIAL and r.entry.name == "Castlevania - Symphony of the Night (USA)"
    assert r.category == "exact"


def test_fallback_and_none():
    r = m.match_title("Completely Unknown Homebrew", idx(NAMES))
    assert r.status == m.FALLBACK and r.entry.is_system and r.score == 0
    r = m.match_title("Completely Unknown Homebrew", idx(NAMES), fallback=False)
    assert r.status == m.NONE and r.entry is None
    assert m.match_title("x", None).status == m.NONE


def test_alternatives_exclude_chosen():
    r = m.match_title("Crash Bandicoot (USA)", idx(NAMES))
    assert r.alternatives and all(a.key != r.entry.key for a, _ in r.alternatives)
    assert any(a.name == "Crash Bandicoot - Warped (USA)" for a, _ in r.alternatives)


def test_disc_variant_and_search():
    i = idx(NAMES)
    e = i.by_lower["final fantasy vii (usa) (disc 1)"]
    assert i.disc_variant(e, 2).name == "Final Fantasy VII (USA) (Disc 2)"
    assert i.disc_variant(e, 3) is e
    hits = i.search("crash")
    assert hits[0][0].name.startswith("Crash Bandicoot")
