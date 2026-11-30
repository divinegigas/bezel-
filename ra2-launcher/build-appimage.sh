#!/usr/bin/env bash
# Build RA2_Launcher-<arch>.AppImage: the launcher (Python + Qt) with the VERA20K engine inside.
#
# The engine ends up in $APPDIR/opt/vera20k with the official AppImage's own layout (usr/bin/vera20k,
# usr/share/vera20k/{Maps,Terrain,languages}). Where it comes from, first match wins:
#
#   VERA_APPIMAGE=/path/to/vera20k-0.4.3-linux-x64.AppImage ./build-appimage.sh   # a downloaded release
#   ./vendor/*.AppImage                                                            # ...or dropped in vendor/
#   VERA_BINARY=/path/to/vera20k VERA_VERSION=0.4.3 ./build-appimage.sh           # a binary you built
#   VERA_FROM_SOURCE=1 VERA_TAG=v0.4.3 ./build-appimage.sh                       # clone + cargo build
#   ./build-appimage.sh                                    # download VERA_TAG (default: latest) from GitHub
#
# Needs: python3 (3.10+), git, curl, network access for the build only. The finished AppImage makes no
# network calls. No game files are bundled.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
BUILD="$ROOT/appimage-build"
PYTHON_VERSION="${PYTHON_VERSION:-3.12}"
VERA_REPO="${VERA_REPO:-YuriPlanet/vera20k}"
VERA_TAG="${VERA_TAG:-latest}"
ARCH="$(uname -m)"
OUT="$ROOT/RA2_Launcher-$ARCH.AppImage"

log() { printf '\033[1;35m==>\033[0m %s\n' "$*"; }
die() { printf '\033[1;31mError:\033[0m %s\n' "$*" >&2; exit 1; }

rm -rf "$BUILD"
mkdir -p "$BUILD"
ENGINE="$BUILD/engine"            # becomes $APPDIR/opt/vera20k
mkdir -p "$ENGINE/usr/bin" "$ENGINE/usr/share/vera20k" "$ENGINE/usr/share/doc/vera20k"

version_from_name() { basename "$1" | grep -oE '[0-9]+\.[0-9]+\.[0-9]+' | head -1 || true; }

engine_from_appimage() {
  local image; image="$(realpath "$1")"
  log "Using VERA20K from $(basename "$image")"
  chmod +x "$image" 2>/dev/null || true
  mkdir -p "$BUILD/vera-extract"
  (cd "$BUILD/vera-extract" && "$image" --appimage-extract >/dev/null)
  local sq="$BUILD/vera-extract/squashfs-root"
  [ -x "$sq/usr/bin/vera20k" ] || die "$(basename "$image") doesn't contain usr/bin/vera20k"
  cp -a "$sq/usr/." "$ENGINE/usr/"
  echo "${VERA_VERSION:-$(version_from_name "$image")}" > "$ENGINE/VERSION"
}

engine_from_binary() {
  local bin="$1" src="${2:-}"
  log "Using VERA20K binary $bin"
  install -m755 "$bin" "$ENGINE/usr/bin/vera20k"
  if [ -n "$src" ]; then
    mkdir -p "$ENGINE/usr/share/vera20k/Maps" "$ENGINE/usr/share/vera20k/Terrain"
    cp "$src"/maps/*.map "$ENGINE/usr/share/vera20k/Maps/" 2>/dev/null || true
    cp "$src"/Terrain/* "$ENGINE/usr/share/vera20k/Terrain/" 2>/dev/null || true
    cp "$src/LICENSE-GPL" "$ENGINE/usr/share/doc/vera20k/" 2>/dev/null || true
  fi
  echo "${VERA_VERSION:-unknown}" > "$ENGINE/VERSION"
}

# 1. The engine
shopt -s nullglob
vendored=("$ROOT"/vendor/*.AppImage)
shopt -u nullglob
if [ -n "${VERA_APPIMAGE:-}" ]; then
  engine_from_appimage "$VERA_APPIMAGE"
elif [ ${#vendored[@]} -gt 0 ]; then
  engine_from_appimage "${vendored[-1]}"
elif [ -n "${VERA_BINARY:-}" ]; then
  engine_from_binary "$VERA_BINARY" "${VERA_SOURCE_DIR:-}"
elif [ -n "${VERA_FROM_SOURCE:-}" ]; then
  tag="$VERA_TAG"; [ "$tag" = latest ] && tag="$(git ls-remote --tags --sort=-v:refname "https://github.com/$VERA_REPO" \
      'v*' | grep -oE 'refs/tags/v[0-9]+\.[0-9]+\.[0-9]+$' | head -1 | sed 's#refs/tags/##')"
  log "Building VERA20K $tag from source (Rust; takes a while)"
  git clone -q --depth 1 --branch "$tag" "https://github.com/$VERA_REPO" "$BUILD/vera-src"
  (cd "$BUILD/vera-src" && cargo build --release --locked --bin vera20k)
  VERA_VERSION="${VERA_VERSION:-${tag#v}}" engine_from_binary "$BUILD/vera-src/target/release/vera20k" "$BUILD/vera-src"
else
  api="https://api.github.com/repos/$VERA_REPO/releases/$([ "$VERA_TAG" = latest ] && echo latest || echo "tags/$VERA_TAG")"
  auth=(); [ -n "${GITHUB_TOKEN:-}" ] && auth=(-H "Authorization: Bearer $GITHUB_TOKEN")
  log "Downloading VERA20K ($VERA_TAG) from github.com/$VERA_REPO"
  url="$(curl -fsSL "${auth[@]}" "$api" | python3 -c '
import json, re, sys
for a in json.load(sys.stdin)["assets"]:
    if re.search(r"linux-x64.*\.AppImage$", a["name"]):
        print(a["browser_download_url"]); break')" || true
  [ -n "$url" ] || die "Couldn't find a Linux AppImage in $VERA_REPO $VERA_TAG. Download it from vera20k.org into vendor/ and run again."
  curl -fsSL --retry 3 -o "$BUILD/$(basename "$url")" "$url"
  engine_from_appimage "$BUILD/$(basename "$url")"
fi
log "Engine: VERA20K $(cat "$ENGINE/VERSION")"

# 2. Build tools in a private venv, so the host Python stays untouched
log "Preparing build tools"
python3 -m venv "$BUILD/venv"
"$BUILD/venv/bin/pip" install -q --upgrade pip python-appimage build

# 3. Our wheel
log "Building ra2-launcher wheel"
"$BUILD/venv/bin/python" -m build --wheel --outdir "$BUILD/wheel" "$ROOT" >/dev/null
WHEEL="$(ls "$BUILD"/wheel/ra2_launcher-*.whl)"

# 4. python-appimage recipe
RECIPE="$BUILD/recipe"
mkdir -p "$RECIPE"
cat > "$RECIPE/requirements.txt" <<EOF
$WHEEL
PySide6-Essentials>=6.5
py7zr>=0.20
EOF
cp "$ROOT/packaging/entrypoint.sh" "$ROOT/packaging/ra2-launcher.desktop" "$ROOT/packaging/ra2-launcher.svg" "$RECIPE/"

log "Building AppDir with Python $PYTHON_VERSION (python-appimage)"
cd "$BUILD"
export APPIMAGE_EXTRACT_AND_RUN=1          # appimagetool without FUSE (containers, CI)
BASE_ARGS=(-p "$PYTHON_VERSION")
if [ -n "${BASE_IMAGE:-}" ]; then
  BASE_ARGS=(-b "$BASE_IMAGE")
elif ! curl -fsS -o /dev/null "https://api.github.com/repos/niess/python-appimage/releases?per_page=1" 2>/dev/null; then
  # python-appimage finds its base image through the GitHub API; if that's unreachable, probe the URLs.
  log "GitHub API unreachable; locating the Python base image directly"
  PV="${PYTHON_VERSION/./}"
  for patch in $(seq 30 -1 0); do
    name="python$PYTHON_VERSION.$patch-cp$PV-cp$PV-manylinux2014_$ARCH.AppImage"
    url="https://github.com/niess/python-appimage/releases/download/python$PYTHON_VERSION/$name"
    if curl -fsIL -o /dev/null "$url" 2>/dev/null; then
      curl -fsSL -o "$BUILD/$name" "$url"; chmod +x "$BUILD/$name"
      BASE_ARGS=(-b "$BUILD/$name"); break
    fi
  done
fi
"$BUILD/venv/bin/python-appimage" build app "${BASE_ARGS[@]}" --no-packaging "$RECIPE"
mv "$(ls -d "$BUILD"/RA2\ Launcher-* | head -1)" "$BUILD/AppDir"
APPDIR="$BUILD/AppDir"

# 5. Put the engine in, trim Qt parts we never use
mkdir -p "$APPDIR/opt"
cp -a "$ENGINE" "$APPDIR/opt/vera20k"
log "Trimming unused Qt components"
SITE="$(ls -d "$APPDIR"/opt/python*/lib/python*/site-packages)"
QT="$SITE/PySide6"
rm -rf "$QT"/Qt/qml "$QT"/Qt/translations "$QT"/include "$QT"/typesystems "$QT"/glue \
       "$QT"/scripts "$QT"/examples "$QT"/doc 2>/dev/null || true
find "$QT" -maxdepth 1 -type f \( -name '*.pyi' -o -name 'designer' -o -name 'linguist' -o -name 'assistant' \
     -o -name 'lupdate' -o -name 'lrelease' -o -name 'qml*' -o -name 'uic' -o -name 'rcc' -o -name 'balsam*' \) -delete
for mod in Qml QmlModels QmlMeta QmlWorkerScript Quick QuickWidgets QuickControls2 QuickTest Pdf PdfWidgets \
           Designer Help Sql Test Concurrent Xml StateMachine RemoteObjects Scxml SerialPort Positioning \
           WebChannel WebSockets NetworkAuth Multimedia MultimediaWidgets SpatialAudio TextToSpeech; do
  rm -f "$QT"/Qt$mod.*.so "$QT"/Qt$mod.abi3.so "$QT"/Qt/lib/libQt6$mod.so* 2>/dev/null || true
done
find "$SITE" -name '__pycache__' -prune -exec rm -rf {} +

# 6. Smoke test before packaging
log "Smoke test"
export QT_QPA_PLATFORM=offscreen
"$APPDIR/AppRun" --version
DETECT="$(APPDIR="$APPDIR" "$APPDIR/AppRun" detect)"
echo "$DETECT"
grep -q "Engine: .*(bundled" <<<"$DETECT" || die "the launcher doesn't see the bundled engine"
"$APPDIR/usr/bin/python$PYTHON_VERSION" -s -c "import PySide6.QtWidgets, PySide6.QtSvg, py7zr, ra2_launcher.gui.main_window"
# vera20k -h prints its usage and exits 1, like the original game's help switch. HOME is a throwaway
# folder because it creates its data folder and log there.
ENGINE_HOME="$(mktemp -d)"
if ! (cd / && HOME="$ENGINE_HOME" APPDIR="$APPDIR" "$APPDIR/opt/vera20k/usr/bin/vera20k" -h 2>&1 || true) \
     | grep -q "Usage: vera20k"; then
  [ -n "${SKIP_ENGINE_TEST:-}" ] || die "the engine doesn't start (vera20k -h). Missing system libs? SKIP_ENGINE_TEST=1 to ignore."
  log "Warning: vera20k -h failed here (ignored)"
fi
rm -rf "$ENGINE_HOME"

# 7. Package
log "Packaging"
APPIMAGETOOL="$("$BUILD/venv/bin/python-appimage" which appimagetool 2>/dev/null || true)"
if [ -z "$APPIMAGETOOL" ] || [ ! -x "$APPIMAGETOOL" ]; then
  APPIMAGETOOL="$(find "${XDG_CACHE_HOME:-$HOME/.cache}/python-appimage" -name 'appimagetool*' -type f 2>/dev/null | head -1 || true)"
fi
if [ -z "$APPIMAGETOOL" ]; then
  curl -fsSL -o "$BUILD/appimagetool" \
    "https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-$ARCH.AppImage"
  chmod +x "$BUILD/appimagetool"
  APPIMAGETOOL="$BUILD/appimagetool"
fi
cd "$ROOT"
ARCH="$ARCH" "$APPIMAGETOOL" --no-appstream "$APPDIR" "$OUT" > "$BUILD/appimagetool.log" 2>&1 \
  || { cat "$BUILD/appimagetool.log"; exit 1; }
chmod +x "$OUT"

log "Built $OUT ($(du -h "$OUT" | cut -f1)) with VERA20K $(cat "$ENGINE/VERSION")"
echo "Run it:  $OUT          (GUI)"
echo "         $OUT detect   (CLI: what it found)"
