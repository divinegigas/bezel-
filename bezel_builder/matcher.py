"""Match games to bezels.

Order: manual choice -> exact name -> serial (PS1, via DuckStation's Redump ``saveName``)
-> normalized title (tags stripped; tie-broken by region / disc / revision) -> fuzzy
(rapidfuzz, with a confidence score) -> system fallback bezel -> none.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

from rapidfuzz import fuzz, process

from .sources import BezelEntry

# Status values, best first. ``category`` groups them for the GUI filters / colours.
EXACT, SERIAL, MANUAL, NORMALIZED, FUZZY, FALLBACK, NONE = (
    "exact", "serial", "manual", "normalized", "fuzzy", "fallback", "none")
CATEGORY = {EXACT: "exact", SERIAL: "exact", MANUAL: "exact", NORMALIZED: "normalized",
            FUZZY: "fuzzy", FALLBACK: "fallback", NONE: "none"}

_TAG = re.compile(r"\s*[\(\[]([^\)\]]*)[\)\]]")
_ARTICLE = re.compile(r"^(.*?),\s*(the|a|an|le|la|les|der|die|das|el|los|il)\b(.*)$", re.I)
_ROMAN = {"ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7", "viii": "8", "ix": "9",
          "x": "10", "xi": "11", "xii": "12", "xiii": "13", "xiv": "14", "xv": "15", "xvi": "16"}
_DISC = re.compile(r"^(?:disc|disk|cd)\s*([0-9]+|[a-z])(?:\s*of\s*\d+)?$", re.I)
_REV = re.compile(r"^(?:rev|v)\s*[0-9a-z.]+$", re.I)
REGIONS = {
    "usa": "us", "us": "us", "u": "us", "america": "us", "canada": "us",
    "europe": "eu", "eu": "eu", "e": "eu", "uk": "eu", "united kingdom": "eu", "germany": "eu",
    "france": "eu", "spain": "eu", "italy": "eu", "netherlands": "eu", "sweden": "eu", "australia": "eu",
    "scandinavia": "eu", "pal": "eu",
    "japan": "jp", "jp": "jp", "j": "jp", "asia": "jp", "korea": "kr", "brazil": "br", "china": "cn",
    "world": "world", "w": "world",
}
_PENALTY_TAGS = ("beta", "proto", "demo", "sample", "pirate", "hack", "unl", "aftermarket", "kiosk",
                 "alt", "bad", "b]", "promo", "debug", "program")


@lru_cache(maxsize=200_000)
def normalize(title: str) -> str:
    """Comparable title: no tags, articles moved, punctuation/case folded, roman numerals as digits."""
    t = _TAG.sub("", title)
    t = t.replace("_", " ")
    m = _ARTICLE.match(t)
    if m:  # "Legend of Zelda, The - A Link..." -> "The Legend of Zelda - A Link..."
        t = f"{m.group(2)} {m.group(1)}{m.group(3)}"
    t = t.lower().replace("&", " and ").replace("'", "").replace("’", "")
    t = re.sub(r"[^0-9a-z]+", " ", t)
    words = [_ROMAN.get(w, w) for w in t.split()]
    return " ".join(words)


@dataclass(frozen=True)
class Tags:
    regions: frozenset[str]
    region_words: frozenset[str]
    disc: int | None
    rev: str | None
    flags: frozenset[str]


@lru_cache(maxsize=200_000)
def parse_tags(title: str) -> Tags:
    regions, words, flags = set(), set(), set()
    disc = rev = None
    for raw in _TAG.findall(title):
        for part in (p.strip().lower() for p in raw.split(",")):
            if not part:
                continue
            if part in REGIONS:
                regions.add(REGIONS[part])
                words.add(part)
                continue
            dm = _DISC.match(part)
            if dm:
                v = dm.group(1)
                disc = int(v) if v.isdigit() else ord(v.lower()) - 96
                continue
            if _REV.match(part):
                rev = part
                continue
            flags.add(part)
    return Tags(frozenset(regions), frozenset(words), disc, rev, frozenset(flags))


def _penalty(flags) -> int:
    return sum(1 for f in flags if any(f.startswith(p) for p in _PENALTY_TAGS))


def tie_break_key(rom_title: str, cand_name: str) -> tuple:
    """Lower is better: same disc, shared region, same revision, fewer odd flags."""
    rt, ct = parse_tags(rom_title), parse_tags(cand_name)
    disc_miss = 0 if (rt.disc or 1) == (ct.disc or 1) else 1
    region_miss = 0 if (rt.regions & ct.regions) or (not rt.regions and "us" in ct.regions) else 1
    if region_miss and "world" in ct.regions:
        region_miss = 0.5
    word_miss = 0 if (rt.region_words & ct.region_words) else 1
    rev_miss = 0 if rt.rev == ct.rev else 1
    odd = _penalty(ct.flags - rt.flags)
    return (disc_miss, odd, region_miss, word_miss, rev_miss, len(cand_name))


@dataclass
class Match:
    status: str
    score: int
    entry: BezelEntry | None
    alternatives: list[tuple[BezelEntry, int]] = field(default_factory=list)
    note: str = ""
    deliberate: bool = False      # the user chose "no bezel" (game or whole system): nothing to review

    @property
    def category(self) -> str:
        return CATEGORY[self.status]


class SystemIndex:
    """Lookup structures over one source's bezels for one system."""

    def __init__(self, entries: list[BezelEntry], fallbacks: list[BezelEntry]):
        self.entries = entries
        self.fallbacks = fallbacks
        self.by_lower: dict[str, BezelEntry] = {}
        self.by_norm: dict[str, list[BezelEntry]] = {}
        for e in entries:
            self.by_lower.setdefault(e.name.lower(), e)
            self.by_norm.setdefault(normalize(e.name), []).append(e)
        self.norm_keys = list(self.by_norm)

    def best_of(self, rom_title: str, cands: list[BezelEntry]) -> BezelEntry:
        return min(cands, key=lambda e: tie_break_key(rom_title, e.name))

    def disc_variant(self, entry: BezelEntry, disc: int) -> BezelEntry:
        """The same game's bezel for another disc number, if the set has one."""
        name = re.sub(r"\((?:Disc|Disk|CD)\s*\d+\)", f"(Disc {disc})", entry.name, flags=re.I)
        return self.by_lower.get(name.lower(), entry)

    def search(self, query: str, limit: int = 50) -> list[tuple[BezelEntry, int]]:
        q = normalize(query)
        if not q:
            return [(e, 0) for e in self.entries[:limit]]
        hits = process.extract(q, self.norm_keys, scorer=fuzz.WRatio, limit=limit)
        out = []
        for key, score, _ in hits:
            for e in sorted(self.by_norm[key], key=lambda e: tie_break_key(query, e.name)):
                out.append((e, int(score)))
        return out[:limit]


def _fuzzy_score(a: str, b: str, **_) -> float:
    return max(fuzz.ratio(a, b), fuzz.token_sort_ratio(a, b))


def match_title(title: str, idx: SystemIndex | None, *, serial_name: str | None = None,
                min_fuzzy: int = 86, fallback: bool = True, n_alternatives: int = 8) -> Match:
    if idx is None or (not idx.entries and not idx.fallbacks):
        return Match(NONE, 0, None, note="no bezel set for this system")

    alts: list[tuple[BezelEntry, int]] = []
    norm = normalize(title)
    if norm and idx.norm_keys:
        for key, score, _ in process.extract(norm, idx.norm_keys, scorer=_fuzzy_score, limit=n_alternatives):
            alts.append((idx.best_of(title, idx.by_norm[key]), int(round(score))))

    def with_alts(m: Match) -> Match:
        seen = {m.entry.key} if m.entry else set()
        m.alternatives = [(e, s) for e, s in alts if e.key not in seen and not seen.add(e.key)]
        return m

    e = idx.by_lower.get(title.lower())
    if e:
        return with_alts(Match(EXACT, 100, e, note="exact file name"))

    if serial_name:
        e = idx.by_lower.get(serial_name.lower())
        if e:
            return with_alts(Match(SERIAL, 100, e, note=f"disc serial → {serial_name}"))
        cands = idx.by_norm.get(normalize(serial_name))
        if cands:
            return with_alts(Match(SERIAL, 97, idx.best_of(serial_name, cands), note=f"disc serial → {serial_name}"))

    cands = idx.by_norm.get(norm)
    if cands:
        best = idx.best_of(title, cands)
        key = tie_break_key(title, best.name)
        score = 96 - 3 * int(key[0]) - 2 * int(key[2] > 0) - int(key[4] > 0)
        return with_alts(Match(NORMALIZED, score, best, note="same title, tags differ"))

    if alts and alts[0][1] >= min_fuzzy:
        best, score = alts[0]
        return with_alts(Match(FUZZY, min(score, 95), best, note="fuzzy title match"))

    if fallback and idx.fallbacks:
        return with_alts(Match(FALLBACK, 0, idx.fallbacks[0], note="system bezel"))
    return with_alts(Match(NONE, 0, None, note="no match"))
