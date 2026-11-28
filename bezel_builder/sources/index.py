"""Bezel Project repository indexes.

An index is the list of bezel PNGs in one repo, kept as compact JSON so matching
works offline and without cloning multi-GB repos. Indexes come from (in order):

1. the user cache (``~/.local/share/bezel-builder/index/``), refreshed on demand;
2. the index bundled with the app (``bezel_builder/data/index/``), built at release time
   by ``tools/build_index.py``.

A refresh uses the GitHub trees API, falling back to a blob-less ``git clone`` if
``git`` is installed.
"""
from __future__ import annotations

import gzip
import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path

from .. import net

OWNER = "thebezelproject"
STYLES = {"theme": "bezelproject-{system}", "sa": "bezelprojectSA-{system}"}
STYLE_LABELS = {"theme": "Bezel Project (Theme)", "sa": "Bezel Project (System Artwork)"}
INDEX_VERSION = 1


@dataclass
class RepoIndex:
    repo: str
    system: str
    branch: str = "master"
    commit: str = ""
    games: dict[str, tuple[str, str]] = field(default_factory=dict)  # name -> (repo path, blob)
    system_pngs: list[tuple[str, str]] = field(default_factory=list)  # (repo path, blob)

    def to_json(self) -> dict:
        return {
            "version": INDEX_VERSION, "repo": self.repo, "system": self.system,
            "branch": self.branch, "commit": self.commit,
            "games": {k: list(v) for k, v in sorted(self.games.items())},
            "system_pngs": [list(p) for p in self.system_pngs],
        }

    @classmethod
    def from_json(cls, d: dict) -> "RepoIndex":
        return cls(
            repo=d["repo"], system=d["system"], branch=d.get("branch", "master"),
            commit=d.get("commit", ""),
            games={k: (v[0], v[1]) for k, v in d.get("games", {}).items()},
            system_pngs=[(p[0], p[1]) for p in d.get("system_pngs", [])],
        )


def repo_name(style: str, system: str) -> str:
    return STYLES[style].format(system=system)


def parse_tree(repo: str, system: str, items: list[tuple[str, str]], commit: str = "",
               branch: str = "master") -> RepoIndex:
    """Build an index from (path, blob sha) pairs of a repo tree.

    Game bezels live in ``retroarch/overlay/GameBezels/<X>/`` (``ArcadeBezels/`` for MAME);
    system fallbacks are the PNGs directly in ``retroarch/overlay/``.
    """
    idx = RepoIndex(repo=repo, system=system, branch=branch, commit=commit)
    for path, sha in items:
        if not path.lower().endswith(".png") or not path.startswith("retroarch/overlay/"):
            continue
        rest = path[len("retroarch/overlay/"):]
        parts = rest.split("/")
        blob = (sha or "")[:12]
        if len(parts) == 1:
            idx.system_pngs.append((path, blob))
        elif (len(parts) == 3 and parts[0] == "GameBezels") or (len(parts) == 2 and parts[0] == "ArcadeBezels"):
            name = parts[-1][:-4]
            # Prefer the first path seen for a name (repos never duplicate names in practice).
            idx.games.setdefault(name, (path, blob))
    idx.system_pngs.sort()
    return idx


def save_index(idx: RepoIndex, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    out = directory / f"{idx.repo}.json.gz"
    data = json.dumps(idx.to_json(), separators=(",", ":")).encode()
    with gzip.open(out, "wb", compresslevel=9) as fh:
        fh.write(data)
    return out


def load_index_file(path: Path) -> RepoIndex:
    with gzip.open(path, "rb") as fh:
        return RepoIndex.from_json(json.loads(fh.read()))


def bundled_index_dir() -> Path | None:
    try:
        p = Path(str(resources.files("bezel_builder") / "data" / "index"))
    except Exception:  # pragma: no cover
        return None
    return p if p.is_dir() else None


def load_index(repo: str, user_dir: Path) -> RepoIndex | None:
    for d in (user_dir, bundled_index_dir()):
        if d is None:
            continue
        p = d / f"{repo}.json.gz"
        if p.is_file():
            try:
                return load_index_file(p)
            except (OSError, ValueError, KeyError):
                continue
    return None


# ---------------------------------------------------------------- refresh

class IndexFetchError(RuntimeError):
    pass


def fetch_index_api(repo: str, system: str, branch: str = "master") -> RepoIndex:
    url = f"https://api.github.com/repos/{OWNER}/{repo}/git/trees/{branch}?recursive=1"
    data = json.loads(net.get_bytes(url, accept="application/vnd.github+json"))
    if data.get("truncated"):
        raise IndexFetchError(f"tree listing for {repo} is truncated")
    items = [(t["path"], t.get("sha", "")) for t in data.get("tree", []) if t.get("type") == "blob"]
    return parse_tree(repo, system, items, commit=data.get("sha", ""), branch=branch)


def fetch_index_git(repo: str, system: str) -> RepoIndex:
    git = shutil.which("git")
    if not git:
        raise IndexFetchError("git is not installed")
    with tempfile.TemporaryDirectory(prefix="bezel-builder-") as tmp:
        url = f"https://github.com/{OWNER}/{repo}"
        subprocess.run([git, "clone", "-q", "--filter=blob:none", "--no-checkout", "--depth", "1", url, tmp],
                       check=True, capture_output=True, timeout=900)
        commit = subprocess.run([git, "-C", tmp, "rev-parse", "HEAD"], check=True, capture_output=True,
                                text=True).stdout.strip()
        branch = subprocess.run([git, "-C", tmp, "rev-parse", "--abbrev-ref", "HEAD"], check=True,
                                capture_output=True, text=True).stdout.strip() or "master"
        out = subprocess.run([git, "-C", tmp, "ls-tree", "-r", "-z", "HEAD", "retroarch/overlay"],
                             check=True, capture_output=True, timeout=300).stdout
    items = []
    for rec in out.split(b"\0"):
        if not rec:
            continue
        meta, _, path = rec.partition(b"\t")
        fields = meta.split()
        if len(fields) >= 3 and fields[1] == b"blob":
            items.append((path.decode("utf-8", "surrogateescape"), fields[2].decode()))
    return parse_tree(repo, system, items, commit=commit, branch=branch)


def refresh_index(style: str, system: str, user_dir: Path) -> RepoIndex:
    repo = repo_name(style, system)
    errors = []
    for fn in (fetch_index_api, fetch_index_git):
        try:
            idx = fn(repo, system)
            save_index(idx, user_dir)
            return idx
        except Exception as e:  # noqa: BLE001 - report every failure reason together
            errors.append(f"{fn.__name__}: {e}")
    raise IndexFetchError(f"could not index {repo}: " + "; ".join(errors))
