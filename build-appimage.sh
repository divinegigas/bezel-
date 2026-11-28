#!/usr/bin/env bash
# Build Bezel_Builder-<arch>.AppImage
#
# Needs: python3 (3.10+), pip, git, cmake, a C compiler, network access (python-appimage base
# image, PyPI wheels, libchdr source). Runs entirely as your user; nothing is installed system-wide.
#
#   ./build-appimage.sh            # build
#   PYTHON_VERSION=3.12 ./build-appimage.sh
#
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
BUILD="$ROOT/appimage-build"
PYTHON_VERSION="${PYTHON_VERSION:-3.12}"
LIBCHDR_REPO="${LIBCHDR_REPO:-https://github.com/rtissera/libchdr}"
LIBCHDR_REF="${LIBCHDR_REF:-master}"
ARCH="$(uname -m)"
OUT="$ROOT/Bezel_Builder-$ARCH.AppImage"

log() { printf '\033[1;35m==>\033[0m %s\n' "$*"; }

rm -rf "$BUILD"
mkdir -p "$BUILD"

# Tools in a private venv (python-appimage), so the host Python stays untouched.
log "Preparing build tools"
python3 -m venv "$BUILD/venv"
"$BUILD/venv/bin/pip" install -q --upgrade pip python-appimage build

# 1. libchdr (BSD-3) for reading PS1 serials from .chd files
log "Building libchdr"
git clone -q --depth 1 --branch "$LIBCHDR_REF" "$LIBCHDR_REPO" "$BUILD/libchdr"
cmake -S "$BUILD/libchdr" -B "$BUILD/libchdr/build" -DCMAKE_BUILD_TYPE=Release \
      -DBUILD_SHARED_LIBS=ON -DINSTALL_STATIC_LIBS=OFF -DWITH_SYSTEM_ZLIB=OFF -DWITH_SYSTEM_ZSTD=OFF >/dev/null
cmake --build "$BUILD/libchdr/build" -j"$(nproc)" >/dev/null
mkdir -p "$ROOT/bezel_builder/_native"
cp -L "$BUILD/libchdr/build/libchdr.so" "$ROOT/bezel_builder/_native/libchdr.so"
cp "$BUILD/libchdr/LICENSE.txt" "$ROOT/bezel_builder/_native/LICENSE.libchdr.txt" 2>/dev/null || true
strip --strip-unneeded "$ROOT/bezel_builder/_native/libchdr.so" || true

# 2. Our wheel (includes the bundled Bezel Project indexes, icons and libchdr)
log "Building bezel-builder wheel"
"$BUILD/venv/bin/python" -m build --wheel --outdir "$BUILD/wheel" "$ROOT" >/dev/null
WHEEL="$(ls "$BUILD"/wheel/bezel_builder-*.whl)"

# 3. python-appimage recipe
log "Assembling AppImage recipe"
RECIPE="$BUILD/recipe"
mkdir -p "$RECIPE"
cat > "$RECIPE/requirements.txt" <<EOF
$WHEEL
PySide6-Essentials>=6.5
EOF
cp "$ROOT/packaging/entrypoint.sh" "$RECIPE/entrypoint.sh"
cp "$ROOT/packaging/bezel-builder.desktop" "$RECIPE/"
cp "$ROOT/packaging/bezel-builder.appdata.xml" "$RECIPE/"
cp "$ROOT/packaging/bezel-builder.svg" "$RECIPE/"

# 4. Build the AppDir (no packaging yet: we trim it first)
log "Building AppDir with Python $PYTHON_VERSION (python-appimage)"
cd "$BUILD"
export APPIMAGE_EXTRACT_AND_RUN=1          # appimagetool without FUSE (containers, CI)
BASE_ARGS=(-p "$PYTHON_VERSION")
if [ -n "${BASE_IMAGE:-}" ]; then
  BASE_ARGS=(-b "$BASE_IMAGE")
elif ! curl -fsS -o /dev/null "https://api.github.com/repos/niess/python-appimage/releases?per_page=1" 2>/dev/null; then
  # python-appimage finds its base image through the GitHub API. If that's unreachable (rate limit,
  # proxy), find the newest manylinux2014 image by probing release download URLs instead.
  log "GitHub API unreachable; locating the Python base image directly"
  PV="${PYTHON_VERSION/./}"
  for patch in $(seq 30 -1 0); do
    name="python$PYTHON_VERSION.$patch-cp$PV-cp$PV-manylinux2014_$ARCH.AppImage"
    url="https://github.com/niess/python-appimage/releases/download/python$PYTHON_VERSION/$name"
    if curl -fsIL -o /dev/null "$url" 2>/dev/null; then
      curl -fsSL -o "$BUILD/$name" "$url"
      chmod +x "$BUILD/$name"
      BASE_ARGS=(-b "$BUILD/$name")
      break
    fi
  done
fi
"$BUILD/venv/bin/python-appimage" build app "${BASE_ARGS[@]}" --no-packaging "$RECIPE"
mv "$(ls -d "$BUILD"/Bezel\ Builder-* | head -1)" "$BUILD/AppDir.final"   # no spaces in paths
APPDIR="$BUILD/AppDir.final"

# 5. Trim Qt parts the app never uses (QML/Quick, translations, dev files, tools)
log "Trimming unused Qt components"
SITE="$(ls -d "$APPDIR"/opt/python*/lib/python*/site-packages)"
QT="$SITE/PySide6"
rm -rf "$QT"/Qt/qml "$QT"/Qt/translations "$QT"/include "$QT"/typesystems "$QT"/glue \
       "$QT"/scripts "$QT"/examples "$QT"/doc 2>/dev/null || true
find "$QT" -maxdepth 1 -type f \( -name '*.pyi' -o -name 'designer' -o -name 'linguist' -o -name 'assistant' \
     -o -name 'lupdate' -o -name 'lrelease' -o -name 'qmllint' -o -name 'qmlformat' -o -name 'qmlls' -o -name 'uic' \
     -o -name 'rcc' -o -name 'balsam*' \) -delete
for mod in Qml QmlModels QmlMeta QmlWorkerScript Quick QuickWidgets QuickControls2 QuickTest Pdf PdfWidgets \
           Designer Help Sql Test Concurrent Xml StateMachine RemoteObjects Scxml SerialPort Positioning \
           WebChannel WebSockets NetworkAuth Multimedia MultimediaWidgets SpatialAudio TextToSpeech; do
  rm -f "$QT"/Qt$mod.*.so "$QT"/Qt$mod.abi3.so "$QT"/Qt/lib/libQt6$mod.so* 2>/dev/null || true
done
find "$SITE" -name '__pycache__' -prune -exec rm -rf {} +
find "$SITE" -name 'tests' -maxdepth 2 -type d -prune -exec rm -rf {} + 2>/dev/null || true

# 6. Smoke-test the trimmed AppDir before packaging
log "Smoke test"
QT_QPA_PLATFORM=offscreen "$APPDIR/AppRun" --version
QT_QPA_PLATFORM=offscreen "$APPDIR/AppRun" detect >/dev/null
QT_QPA_PLATFORM=offscreen "$APPDIR/usr/bin/python$PYTHON_VERSION" -s -c \
  "import PySide6.QtWidgets, PySide6.QtSvg, bezel_builder.gui.main_window; from bezel_builder.identify import chd; assert chd.available(), 'libchdr missing'"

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
UPDATE_ARGS=()
if [ -n "${UPDATE_INFO:-}" ]; then      # e.g. gh-releases-zsync|owner|repo|latest|Bezel_Builder-x86_64.AppImage.zsync
  UPDATE_ARGS=(-u "$UPDATE_INFO")
fi
cd "$ROOT"
ARCH="$ARCH" "$APPIMAGETOOL" --no-appstream "${UPDATE_ARGS[@]}" "$APPDIR" "$OUT" > "$BUILD/appimagetool.log" 2>&1 || { cat "$BUILD/appimagetool.log"; exit 1; }
chmod +x "$OUT"

log "Built $OUT ($(du -h "$OUT" | cut -f1))"
echo "Run it:  $OUT          (GUI)"
echo "         $OUT --help   (CLI)"
