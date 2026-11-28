#!/usr/bin/env python3
"""Print the CHANGELOG.md section for a version (used as GitHub release notes)."""
import re
import sys
from pathlib import Path

version = sys.argv[1]
text = (Path(__file__).resolve().parents[1] / "CHANGELOG.md").read_text()
m = re.search(rf"^## {re.escape(version)}\b.*?\n(.*?)(?=^## |\Z)", text, re.M | re.S)
body = m.group(1).strip() if m else f"Bezel Builder {version}"
print(body + "\n\n**Install:** download `Bezel_Builder-x86_64.AppImage`, make it executable and run it. "
      "Already have it? The app updates itself: look for the banner, or More → Check for updates.")
