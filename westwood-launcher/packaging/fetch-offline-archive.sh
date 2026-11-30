#!/usr/bin/env bash
# Makes the offline archive: a local copy of everything the OpenD2K launcher and its AppImage
# would otherwise need from the internet. Run it once while online; after that, building the
# AppImage and installing art packs need no network.
#
#   packaging/fetch-offline-archive.sh [--version 0.0.4] [--dest offline-archive] [--skip NAME]... [--game-only]
#
# --game-only fetches only the game tarball and the AppImage tools (what a build needs; CI).
#
# Writes:
#   <dest>/opend2k-<version>/OpenD2K-<version>-linux-x86_64.tar.gz   the game (official build)
#   <dest>/opend2k-<version>/artpack-manifest.json                    the release's art pack list
#   <dest>/opend2k-<version>/OpenD2K-*-pack-<version>.zip             every pack it lists (~1 GB)
#   <dest>/opend2k-<version>/SHA256SUMS
#   <dest>/tools/appimagetool-x86_64.AppImage, runtime-x86_64          for building the AppImage
#   <dest>/tools/SHA256SUMS
#
# Art pack zips are checked against the SHA-256 in the release's manifest. The game tarball is
# checked against the sum pinned below when the version is known; otherwise its sum is recorded
# on first download and checked on every later run. Re-running only fetches what is missing or
# damaged, so an interrupted run can simply be started again.
#
# Licences: the game is GPL-3.0-or-later; the art packs are CC BY-NC-SA 4.0 (photo terrain CC0).
# Keep the archive for your own use.
set -euo pipefail

VERSION=0.0.4
DEST=offline-archive
SKIP=()
GAME_ONLY=0
while [ $# -gt 0 ]; do
    case "$1" in
        --version) VERSION=$2; shift 2 ;;
        --dest) DEST=$2; shift 2 ;;
        --skip) SKIP+=("$2"); shift 2 ;;
        --game-only) GAME_ONLY=1; shift ;;
        -h|--help) sed -n '2,26p' "$0"; exit 0 ;;
        *) echo "unknown option $1" >&2; exit 2 ;;
    esac
done

# Sums checked by hand against the official downloads.
declare -A PINNED=(
    [OpenD2K-0.0.4-linux-x86_64.tar.gz]=29c167f0d3af1eed64fa4e03c3c5a150f1763760f095f01aacb42b4a57fc1f83
)

BASE="https://github.com/OpenD2K/opend2k/releases/download/v$VERSION"
REL="$DEST/opend2k-$VERSION"
TOOLS="$DEST/tools"
mkdir -p "$REL" "$TOOLS"

for tool in curl sha256sum python3; do
    command -v "$tool" >/dev/null || { echo "needs $tool" >&2; exit 1; }
done

sum_of() { sha256sum "$1" | cut -d' ' -f1; }

# The sum recorded in a SHA256SUMS file for a name (empty if none).
recorded() { [ -f "$1" ] && awk -v n="$2" '$2 == n || $2 == "*"n { print $1 }' "$1" | head -n1 || true; }

record() { # file name sum
    local f=$1 n=$2 s=$3
    touch "$f"
    grep -v "  $n\$" "$f" > "$f.tmp" || true
    echo "$s  $n" >> "$f.tmp"
    sort -k2 "$f.tmp" > "$f"
    rm -f "$f.tmp"
}

# fetch URL DIR NAME EXPECTED_SUM ("" = trust on first use, then check)
fetch() {
    local url=$1 dir=$2 name=$3 want=$4 out="$2/$3"
    local sums="$dir/SHA256SUMS"
    [ -z "$want" ] && want=$(recorded "$sums" "$name")
    if [ -f "$out" ] && [ -n "$want" ] && [ "$(sum_of "$out")" = "$want" ]; then
        echo "ok        $name"
        record "$sums" "$name" "$want"
        return
    fi
    echo "download  $name"
    curl -fL -# --retry 3 --retry-delay 5 -C - -o "$out.part" "$url" || curl -fL -# --retry 3 -o "$out.part" "$url"
    local got
    got=$(sum_of "$out.part")
    if [ -n "$want" ] && [ "$got" != "$want" ]; then
        echo "  SHA-256 mismatch for $name: got $got, expected $want" >&2
        rm -f "$out.part"
        return 1
    fi
    mv "$out.part" "$out"
    record "$sums" "$name" "$got"
}

TARBALL="OpenD2K-$VERSION-linux-x86_64.tar.gz"
fetch "$BASE/$TARBALL" "$REL" "$TARBALL" "${PINNED[$TARBALL]:-}"

# The manifest itself has no published sum: keep the copy we have unless it is missing.
if [ ! -f "$REL/artpack-manifest.json" ]; then
    echo "download  artpack-manifest.json"
    curl -fL --retry 3 -o "$REL/artpack-manifest.json.part" "$BASE/artpack-manifest.json"
    mv "$REL/artpack-manifest.json.part" "$REL/artpack-manifest.json"
fi
record "$REL/SHA256SUMS" artpack-manifest.json "$(sum_of "$REL/artpack-manifest.json")"

# name file sha256 size, one line per pack.
python3 -I - "$REL/artpack-manifest.json" > "$REL/.packs" <<'EOF'
import json, sys
m = json.load(open(sys.argv[1]))
for p in [m] + m.get("extras", []):
    if p.get("file") and "/" not in p["file"] and "/" not in p.get("name", "/"):
        print(p["name"], p["file"], p.get("sha256", ""), p.get("size", 0))
EOF
failed=0
while read -r name file sum size; do
    [ $GAME_ONLY = 1 ] && { echo "skip      $file"; continue; }
    for s in "${SKIP[@]:-}"; do [ "$s" = "$name" ] && { echo "skip      $file"; continue 2; }; done
    printf -v mb '%d MB' $((size / 1048576))
    echo "pack      $name ($mb)"
    fetch "$BASE/$file" "$REL" "$file" "$sum" || failed=1
done < "$REL/.packs"
rm -f "$REL/.packs"

# The AppImage tools are rolling ("continuous") builds: recorded on first download.
fetch https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage \
    "$TOOLS" appimagetool-x86_64.AppImage ""
fetch https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64 \
    "$TOOLS" runtime-x86_64 ""
chmod +x "$TOOLS/appimagetool-x86_64.AppImage"

echo
du -sh "$REL" "$TOOLS"
[ $failed = 0 ] || { echo "Some downloads failed; run again to retry them." >&2; exit 1; }
echo "Offline archive complete: $REL"
