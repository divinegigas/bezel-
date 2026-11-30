"""Find, check and start the VERA20K engine."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import paths

HERE = Path(__file__).resolve().parent
# Inside our AppImage the official VERA20K AppImage is extracted to $APPDIR/opt/vera20k (build-appimage.sh),
# keeping its usr/bin + usr/share/vera20k layout so the engine finds its maps, terrain and languages.
BUNDLED_REL = Path("opt/vera20k")
# Environment the AppImage runtime / python-appimage set for *us*; the engine must not inherit them.
STRIP_ENV = ("APPIMAGE", "ARGV0", "OWD", "PYTHONHOME", "PYTHONPATH", "PYTHONNOUSERSITE", "PYTHONDONTWRITEBYTECODE",
             "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH", "SSL_CERT_FILE", "TCL_LIBRARY", "TK_LIBRARY")


@dataclass
class Engine:
    path: Path
    kind: str           # "bundled" | "appimage" | "binary"
    version: str

    def command(self, mod: str | None) -> list[str]:
        args = [str(self.path)]
        args += ["--mod", mod] if mod else ["--no-mod"]
        return args

    def environment(self) -> dict[str, str]:
        env = dict(os.environ)
        appdir = env.get("APPDIR", "")
        for k in STRIP_ENV:
            env.pop(k, None)
        if self.kind != "bundled":
            # A separate AppImage or binary: it isn't inside our mount, so our APPDIR means nothing to it.
            env.pop("APPDIR", None)
        # Keep APPDIR for the bundled engine: VERA20K then works in ~/.local/share/VERA20k like its own
        # AppImage does. APPIMAGE is dropped on purpose: with it set, VERA20K's updater would offer to
        # replace *this* launcher's AppImage with a plain VERA20K release (and would go online to check).
        if appdir and env.get("LD_LIBRARY_PATH"):
            keep = [p for p in env["LD_LIBRARY_PATH"].split(":") if p and not p.startswith(appdir)]
            if keep:
                env["LD_LIBRARY_PATH"] = ":".join(keep)
            else:
                env.pop("LD_LIBRARY_PATH")
        return env


def _version_file(root: Path) -> str:
    try:
        return (root / "VERSION").read_text().strip() or "unknown"
    except OSError:
        return "unknown"


def _from_name(p: Path) -> str:
    m = re.search(r"(\d+\.\d+\.\d+)", p.name)
    return m.group(1) if m else "unknown"


def describe(path: Path) -> Engine:
    path = Path(path).expanduser()
    if path.suffix.lower() == ".appimage":
        return Engine(path, "appimage", _from_name(path))
    return Engine(path, "binary", _version_file(path.parent.parent.parent) if path.parent.name == "bin"
                  else "unknown")


def find(override: str = "") -> Engine | None:
    """The engine to run: a path from settings, else the one bundled in our AppImage, else a dev copy."""
    if override:
        p = Path(override).expanduser()
        return describe(p) if p.is_file() else None
    appdir = os.environ.get("APPDIR")
    if appdir:
        root = Path(appdir) / BUNDLED_REL
        exe = root / "usr/bin/vera20k"
        if exe.is_file():
            return Engine(exe, "bundled", _version_file(root))
    # Running from source: ra2-launcher/vendor/ holds an extracted engine or a VERA20K AppImage.
    vendor = HERE.parent / "vendor"
    exe = vendor / "vera20k/usr/bin/vera20k"
    if exe.is_file():
        return Engine(exe, "binary", _version_file(vendor / "vera20k"))
    images = sorted(vendor.glob("*.AppImage")) if vendor.is_dir() else []
    if images:
        return describe(images[-1])
    on_path = shutil.which("vera20k")
    if on_path:
        return Engine(Path(on_path), "binary", "unknown")
    return None


ICD_DIRS = ("/usr/share/vulkan/icd.d", "/etc/vulkan/icd.d", "/usr/local/share/vulkan/icd.d",
            "/usr/lib/x86_64-linux-gnu/GL/vulkan/icd.d")


@dataclass
class Vulkan:
    ok: bool
    detail: str


def vulkan_status(run_vulkaninfo: bool = True) -> Vulkan:
    """Is there a Vulkan driver? ICD manifests are the cheap test; vulkaninfo, if installed, names the GPU."""
    icds: list[str] = []
    env = os.environ.get("VK_DRIVER_FILES") or os.environ.get("VK_ICD_FILENAMES")
    if env:
        icds += [p for p in env.split(":") if p and Path(p).is_file()]
    dirs = list(ICD_DIRS) + [str(paths.data_home() / "vulkan/icd.d")]
    for d in dirs:
        try:
            icds += [str(p) for p in Path(d).glob("*.json")]
        except OSError:
            pass
    gpu = ""
    vi = shutil.which("vulkaninfo") if run_vulkaninfo else None
    if vi:
        try:
            r = subprocess.run([vi, "--summary"], capture_output=True, text=True, timeout=8)
            names = re.findall(r"deviceName\s*=\s*(.+)", r.stdout)
            names = [n.strip() for n in names if "llvmpipe" not in n.lower()] or [n.strip() for n in names]
            if names:
                gpu = names[0]
        except (OSError, subprocess.SubprocessError):
            pass
    if gpu:
        return Vulkan(True, gpu)
    if icds:
        drivers = sorted({Path(p).stem.split("_icd")[0].split(".")[0] for p in icds})
        return Vulkan(True, "driver: " + ", ".join(drivers[:3]))
    return Vulkan(False, "no Vulkan driver found (sudo dnf install mesa-vulkan-drivers)")


def tail(path: Path, lines: int = 50) -> str:
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 256 * 1024))
            data = f.read().decode("utf-8", "replace")
    except OSError:
        return ""
    return "\n".join(data.splitlines()[-lines:])


def launch_log() -> Path:
    return paths.logs_dir() / "last-launch.log"


def start(engine: Engine, mod: str | None) -> subprocess.Popen:
    """Start the game; stdout and stderr go to logs/last-launch.log."""
    paths.vera_dir().mkdir(parents=True, exist_ok=True)
    log = launch_log()
    log.parent.mkdir(parents=True, exist_ok=True)
    out = open(log, "wb")
    try:
        if engine.kind != "appimage" and not os.access(engine.path, os.X_OK):
            raise PermissionError(f"{engine.path} isn't executable")
        return subprocess.Popen(engine.command(mod), cwd=paths.vera_dir(), env=engine.environment(),
                                stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                start_new_session=True)
    finally:
        out.close()
