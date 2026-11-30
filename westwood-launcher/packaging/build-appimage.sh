#!/usr/bin/env bash
# Builds the OpenD2K Launcher AppImage from the offline archive (no network needed once the
# archive exists and the Rust dependencies are in Cargo's cache).
#
#   packaging/build-appimage.sh [--with-art] [ARCHIVE_RELEASE_DIR]
#
# --with-art puts the archive's art packs inside the AppImage (~1.2 GB, one file that needs
# nothing else); the launcher then installs them from there.
#
# ARCHIVE_RELEASE_DIR defaults to the newest offline-archive/opend2k-<version>. The AppImage
# goes to dist/. Contents:
#   AppRun                      starts the window; `AppRun cli ...` the command line, `AppRun d2k ...` the game
#   usr/bin/westwood-launcher-gui, usr/bin/westwood-launcher
#   opend2k/                    the official OpenD2K Linux release, unchanged (d2k, libSDL3, assets, campaigns)
#   *.desktop, icon
# The art packs are NOT inside: keep offline-archive/ next to the AppImage and the launcher
# installs them from there.
set -euo pipefail

HERE=$(cd "$(dirname "$0")/.." && pwd)
cd "$HERE"
WITH_ART=0
if [ "${1:-}" = --with-art ]; then WITH_ART=1; shift; fi
ARCHIVE=${1:-$(ls -d offline-archive/opend2k-* 2>/dev/null | sort -V | tail -n1)}
[ -n "$ARCHIVE" ] && [ -d "$ARCHIVE" ] || { echo "no offline archive: run packaging/fetch-offline-archive.sh first" >&2; exit 1; }
ARCHIVE=$(cd "$ARCHIVE" && pwd)
TOOLS=$(dirname "$ARCHIVE")/tools
TARBALL=$(ls "$ARCHIVE"/OpenD2K-*-linux-x86_64.tar.gz | head -n1)
GAME_VERSION=$(basename "$TARBALL" | sed -E 's/^OpenD2K-(.*)-linux-x86_64\.tar\.gz$/\1/')
LAUNCHER_VERSION=$(sed -nE 's/^version = "(.*)"/\1/p' Cargo.toml | head -n1)

# The tarball must match the archive's recorded sum.
( cd "$ARCHIVE" && grep " $(basename "$TARBALL")\$" SHA256SUMS | sha256sum -c --quiet - ) \
    || { echo "$TARBALL does not match $ARCHIVE/SHA256SUMS" >&2; exit 1; }
( cd "$TOOLS" && sha256sum -c --quiet SHA256SUMS ) || { echo "tools do not match $TOOLS/SHA256SUMS" >&2; exit 1; }

echo "== building the launcher $LAUNCHER_VERSION"
# Linked against an old glibc (with cargo-zigbuild) so the launcher never needs a newer glibc
# than OpenD2K itself (2.38); a plain build would need the build machine's glibc.
#   pip install ziglang && cargo install cargo-zigbuild
if cargo zigbuild --help >/dev/null 2>&1; then
    cargo zigbuild --release --locked --target x86_64-unknown-linux-gnu.2.31 -p westwood-launcher -p westwood-launcher-gui
    BIN=target/x86_64-unknown-linux-gnu/release
else
    echo "   (cargo-zigbuild not found: building for this machine's glibc)"
    cargo build --release --locked -p westwood-launcher -p westwood-launcher-gui
    BIN=target/release
fi

APPDIR=target/appimage/AppDir
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin" "$APPDIR/opend2k"
echo "== OpenD2K $GAME_VERSION from $TARBALL"
tar xzf "$TARBALL" --strip-components=1 -C "$APPDIR/opend2k"
install -m755 "$BIN/westwood-launcher" "$BIN/westwood-launcher-gui" "$APPDIR/usr/bin/"
install -m755 packaging/AppRun "$APPDIR/AppRun"
install -m644 packaging/westwood-launcher-opend2k.desktop "$APPDIR/"
install -m644 "$APPDIR/opend2k/opend2k.png" "$APPDIR/westwood-launcher-opend2k.png"
ln -s westwood-launcher-opend2k.png "$APPDIR/.DirIcon"
# Which release's art packs the window's Download button fetches.
echo "$GAME_VERSION" > "$APPDIR/opend2k-version"
SUFFIX=""
if [ $WITH_ART = 1 ]; then
    REL="$APPDIR/offline-archive/$(basename "$ARCHIVE")"
    mkdir -p "$REL"
    echo "== bundling the art packs"
    ( cd "$ARCHIVE" && grep -v -- "-linux-x86_64.tar.gz\$" SHA256SUMS | sha256sum -c --quiet - ) \
        || { echo "the archive's art packs do not match SHA256SUMS" >&2; exit 1; }
    cp "$ARCHIVE"/artpack-manifest.json "$ARCHIVE"/*.zip "$REL/"
    grep -v -- "-linux-x86_64.tar.gz\$" "$ARCHIVE/SHA256SUMS" > "$REL/SHA256SUMS"
    SUFFIX="-with-3d-art"
fi

# The oldest glibc this AppImage runs on: the highest GLIBC_ symbol any binary needs.
need=$(for f in "$APPDIR"/usr/bin/* "$APPDIR"/opend2k/d2k "$APPDIR"/opend2k/libSDL3.so.0.*; do
    objdump -T "$f" 2>/dev/null | grep -o 'GLIBC_[0-9.]*'
done | sort -Vu | tail -n1)
game_need=$(objdump -T "$APPDIR/opend2k/d2k" | grep -o 'GLIBC_[0-9.]*' | sort -Vu | tail -n1)
echo "== needs $need or newer (OpenD2K itself: $game_need; Fedora 39 has GLIBC_2.38)"
if [ "$need" != "$game_need" ] && [ "${ALLOW_NEWER_GLIBC:-0}" != 1 ]; then
    echo "The launcher needs a newer glibc than OpenD2K. Install cargo-zigbuild (see above)," >&2
    echo "or set ALLOW_NEWER_GLIBC=1 to build for this machine only." >&2
    exit 1
fi

mkdir -p dist
OUT="dist/OpenD2K-Launcher-$LAUNCHER_VERSION-opend2k-$GAME_VERSION$SUFFIX-x86_64.AppImage"
rm -f "$OUT"
# appimagetool is itself an AppImage; extract-and-run avoids needing FUSE while building.
APPIMAGE_EXTRACT_AND_RUN=1 ARCH=x86_64 "$TOOLS/appimagetool-x86_64.AppImage" \
    --no-appstream --runtime-file "$TOOLS/runtime-x86_64" "$APPDIR" "$OUT"
sha256sum "$OUT" | tee "$OUT.sha256"
echo "== $OUT"
