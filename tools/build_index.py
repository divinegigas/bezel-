#!/usr/bin/env python3
"""Build the bundled Bezel Project indexes (file lists only, no images).

Run at release time:  python3 tools/build_index.py [--styles theme sa] [--systems PSX SNES ...]
Writes bezel_builder/data/index/<repo>.json.gz
"""
from __future__ import annotations

import argparse
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from bezel_builder.sources import index as ix  # noqa: E402
from bezel_builder.systems import all_bezel_systems  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--styles", nargs="*", default=["theme", "sa"])
    ap.add_argument("--systems", nargs="*", default=all_bezel_systems())
    ap.add_argument("--out", type=Path, default=ROOT / "bezel_builder" / "data" / "index")
    ap.add_argument("--jobs", type=int, default=6)
    a = ap.parse_args()

    jobs = [(st, sy) for st in a.styles for sy in a.systems]
    failures = 0
    with ThreadPoolExecutor(a.jobs) as pool:
        futs = {}
        for st, sy in jobs:
            repo = ix.repo_name(st, sy)
            if (a.out / f"{repo}.json.gz").exists():
                print(f"skip {repo} (exists)")
                continue
            futs[pool.submit(_one, st, sy)] = repo
        for f in as_completed(futs):
            repo = futs[f]
            try:
                idx = f.result()
                ix.save_index(idx, a.out)
                print(f"ok   {repo}: {len(idx.games)} games, {len(idx.system_pngs)} system pngs")
            except Exception as e:  # noqa: BLE001
                failures += 1
                print(f"FAIL {repo}: {e}")
    return 1 if failures else 0


def _one(style: str, system: str) -> ix.RepoIndex:
    repo = ix.repo_name(style, system)
    try:
        return ix.fetch_index_api(repo, system)
    except Exception:  # noqa: BLE001
        return ix.fetch_index_git(repo, system)


if __name__ == "__main__":
    raise SystemExit(main())
