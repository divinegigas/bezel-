"""Background work for the GUI: long tasks and thumbnail loading off the UI thread."""
from __future__ import annotations

import hashlib
import traceback
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot
from PySide6.QtGui import QImage

from .. import preview
from ..sources import BezelEntry


class TaskSignals(QObject):
    progress = Signal(int, int, str)
    finished = Signal(object)
    failed = Signal(str)


class Task(QRunnable):
    """Run ``fn(progress)`` on the thread pool; report progress/result through Qt signals.

    Running tasks are kept referenced in ``_live`` until they report back: otherwise Python may
    garbage-collect the wrapper (and its signals object) while the pool still runs it, and the
    result signal is silently lost.
    """
    _live: set["Task"] = set()

    def __init__(self, fn: Callable):
        super().__init__()
        self.setAutoDelete(False)
        self.fn = fn
        self.signals = TaskSignals()
        Task._live.add(self)
        self.signals.finished.connect(self._release)
        self.signals.failed.connect(self._release)

    def _release(self, *_):
        Task._live.discard(self)

    @Slot()
    def run(self) -> None:
        def progress(d, t, m):
            try:
                self.signals.progress.emit(d, t, m)
            except RuntimeError:      # receiver gone (window closed while working)
                pass
        try:
            res = self.fn(progress)
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self._emit(self.signals.failed, f"{type(e).__name__}: {e}")
            return
        self._emit(self.signals.finished, res)

    @staticmethod
    def _emit(signal, value) -> None:
        try:
            signal.emit(value)
        except RuntimeError:          # the window that wanted this result has been closed
            pass


class ThumbSignals(QObject):
    ready = Signal(str, QImage)       # entry key, image
    failed = Signal(str)


class _ThumbJob(QRunnable):
    def __init__(self, loader: "ThumbnailLoader", entry: BezelEntry, size):
        super().__init__()
        self.loader, self.entry, self.size = loader, entry, size

    def run(self) -> None:
        key = self.entry.key
        try:
            dest = self.loader.thumb_path(self.entry, self.size)
            if not dest.is_file():
                src = self.loader.engine.local_image(self.entry, download=not self.loader.engine.offline)
                if src is None:
                    raise FileNotFoundError(self.entry.name)
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_suffix(f".{id(self)}.tmp.jpg")
                preview.thumbnail(src, self.size).save(tmp, quality=88)
                tmp.replace(dest)
            img = QImage(str(dest))
            if img.isNull():
                raise ValueError("bad thumbnail")
            self.loader.signals.ready.emit(key, img)
        except Exception:  # noqa: BLE001
            self.loader.signals.failed.emit(key)
        finally:
            self.loader._done(key)


class ThumbnailLoader:
    """Loads (downloading if needed) bezel thumbnails with a small dedicated pool."""

    def __init__(self, engine, threads: int = 6):
        self.engine = engine
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(threads)
        self.signals = ThumbSignals()
        self.cache: dict[str, QImage] = {}
        self.failed: set[str] = set()
        self._pending: set[str] = set()
        self.signals.ready.connect(self._store)
        self.signals.failed.connect(self.failed.add)

    def thumb_path(self, entry: BezelEntry, size) -> Path:
        h = hashlib.sha1(f"v2|{entry.key}|{entry.blob}|{size}".encode()).hexdigest()[:20]
        return self.engine.cache_root / "thumbs" / f"{h}.jpg"

    def _store(self, key: str, img: QImage) -> None:
        self.cache[key] = img

    def _done(self, key: str) -> None:
        self._pending.discard(key)

    def get(self, entry: BezelEntry | None, size=(400, 225)) -> QImage | None:
        if entry is None:
            return None
        key = entry.key
        if key in self.cache:
            return self.cache[key]
        if key in self.failed or key in self._pending:
            return None
        self._pending.add(key)
        self.pool.start(_ThumbJob(self, entry, size))
        return None

    def clear_queue(self) -> None:
        self.pool.clear()
        self._pending.clear()
