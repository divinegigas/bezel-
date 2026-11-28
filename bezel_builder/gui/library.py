"""Library grid: list model, filtering proxy and the card delegate."""
from __future__ import annotations

from PySide6.QtCore import QAbstractListModel, QModelIndex, QRect, QRectF, QSize, QSortFilterProxyModel, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QStyle, QStyledItemDelegate

from . import theme

GameRole = Qt.UserRole + 1
MatchRole = Qt.UserRole + 2
CategoryRole = Qt.UserRole + 3
SystemRole = Qt.UserRole + 4
ScoreRole = Qt.UserRole + 5
KeyRole = Qt.UserRole + 6


class GameModel(QAbstractListModel):
    def __init__(self, engine, thumbs, parent=None):
        super().__init__(parent)
        self.engine = engine
        self.thumbs = thumbs
        self.games = []
        self._row = {}
        thumbs.signals.ready.connect(self._thumb_ready)
        self._by_entry: dict[str, list[int]] = {}

    def reset(self, games) -> None:
        self.beginResetModel()
        self.games = list(games)
        self._row = {g.key: i for i, g in enumerate(self.games)}
        self._reindex()
        self.endResetModel()

    def _reindex(self):
        self._by_entry = {}
        for i, g in enumerate(self.games):
            m = self.engine.matches.get(g.key)
            if m and m.entry:
                self._by_entry.setdefault(m.entry.key, []).append(i)

    def refresh_game(self, key: str) -> None:
        r = self._row.get(key)
        if r is not None:
            self._reindex()
            idx = self.index(r)
            self.dataChanged.emit(idx, idx)

    def refresh_all(self) -> None:
        self._reindex()
        if self.games:
            self.dataChanged.emit(self.index(0), self.index(len(self.games) - 1))

    def _thumb_ready(self, entry_key: str, _img) -> None:
        for r in self._by_entry.get(entry_key, []):
            idx = self.index(r)
            self.dataChanged.emit(idx, idx, [Qt.DecorationRole])

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.games)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        g = self.games[index.row()]
        m = self.engine.matches.get(g.key)
        if role == Qt.DisplayRole:
            return g.display_title
        if role == GameRole:
            return g
        if role == MatchRole:
            return m
        if role == CategoryRole:
            return m.category if m else "none"
        if role == ScoreRole:
            return m.score if m else 0
        if role == SystemRole:
            return g.system.key
        if role == KeyRole:
            return g.key
        if role == Qt.DecorationRole:
            return self.thumbs.get(m.entry) if m and m.entry else None
        if role == Qt.ToolTipRole:
            if not m:
                return g.path.name
            target = m.entry.name if m.entry else "—"
            return f"{g.path.name}\n→ {target}\n{theme.STATUS_LABELS[m.category]} · {m.note}"
        return None


class GameFilter(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.systems: set[str] | None = None
        self.categories: set[str] = set(theme.STATUS_COLORS)
        self.low_only = False
        self.low_threshold = 92
        self.text = ""

    def set(self, **kw) -> None:
        if hasattr(self, "beginFilterChange"):       # Qt >= 6.9
            self.beginFilterChange()
            for k, v in kw.items():
                setattr(self, k, v)
            self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        else:
            for k, v in kw.items():
                setattr(self, k, v)
            self.invalidateFilter()

    def filterAcceptsRow(self, row, parent) -> bool:
        idx = self.sourceModel().index(row, 0, parent)
        if self.systems is not None and idx.data(SystemRole) not in self.systems:
            return False
        cat = idx.data(CategoryRole)
        if cat not in self.categories:
            return False
        if self.low_only:
            low = cat in ("fuzzy", "fallback", "none") or (idx.data(ScoreRole) or 0) < self.low_threshold
            if not low:
                return False
        if self.text:
            g = idx.data(GameRole)
            hay = f"{g.display_title} {g.path.name}".lower()
            m = idx.data(MatchRole)
            if m and m.entry:
                hay += " " + m.entry.name.lower()
            if not all(t in hay for t in self.text.lower().split()):
                return False
        return True


class CardDelegate(QStyledItemDelegate):
    """Draws a game card: bezel thumbnail, confidence pill, title and system."""

    def __init__(self, scale: float = 1.0, parent=None):
        super().__init__(parent)
        self.scale = scale

    def card_size(self) -> QSize:
        k = self.scale
        return QSize(int(272 * k), int(153 * k + 70 * k))

    def sizeHint(self, option, index) -> QSize:
        s = self.card_size()
        return QSize(s.width() + int(14 * self.scale), s.height() + int(14 * self.scale))

    def paint(self, p: QPainter, option, index) -> None:
        k = self.scale
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRect(option.rect.x() + int(7 * k), option.rect.y() + int(7 * k),
                  self.card_size().width(), self.card_size().height())
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        cat = index.data(CategoryRole) or "none"
        col = QColor(theme.STATUS_COLORS[cat])

        path = QPainterPath()
        path.addRoundedRect(QRectF(r), 12 * k, 12 * k)
        p.fillPath(path, QColor(theme.SURFACE_2 if (hover or selected) else theme.SURFACE))
        p.setPen(QPen(QColor(theme.ACCENT) if selected else QColor(theme.BORDER), 2 if selected else 1))
        p.drawPath(path)

        # thumbnail area (16:9)
        pad = int(8 * k)
        tr = QRect(r.x() + pad, r.y() + pad, r.width() - 2 * pad, int((r.width() - 2 * pad) * 9 / 16))
        tpath = QPainterPath()
        tpath.addRoundedRect(QRectF(tr), 8 * k, 8 * k)
        p.save()
        p.setClipPath(tpath)
        p.fillRect(tr, QColor("#0a0c10"))
        img = index.data(Qt.DecorationRole)
        if img is not None and not img.isNull():
            p.drawImage(tr, img)
        else:
            p.setPen(QColor(theme.TEXT_FAINT))
            f = QFont(option.font)
            f.setPointSizeF(f.pointSizeF() * 0.95)
            p.setFont(f)
            m = index.data(MatchRole)
            msg = "No bezel" if (m is None or m.entry is None) else "Loading…"
            p.drawText(tr, Qt.AlignCenter, msg)
        p.restore()

        # status pill (top-left over the thumbnail)
        label = theme.STATUS_LABELS[cat]
        score = index.data(ScoreRole) or 0
        if cat in ("fuzzy", "normalized"):
            label = f"{label} {score}%"
        f = QFont(option.font)
        f.setPointSizeF(option.font.pointSizeF() * 0.82)
        f.setBold(True)
        fm = QFontMetrics(f)
        pw, ph = fm.horizontalAdvance(label) + int(22 * k), fm.height() + int(6 * k)
        pr = QRectF(tr.x() + 6 * k, tr.y() + 6 * k, pw, ph)
        pill = QPainterPath()
        pill.addRoundedRect(pr, ph / 2, ph / 2)
        bg = QColor(10, 12, 16, 215)
        p.fillPath(pill, bg)
        p.setBrush(col)
        p.setPen(Qt.NoPen)
        dot = 7 * k
        p.drawEllipse(QRectF(pr.x() + 8 * k, pr.center().y() - dot / 2, dot, dot))
        p.setPen(QColor(theme.TEXT))
        p.setFont(f)
        p.drawText(pr.adjusted(17 * k, 0, 0, 0), Qt.AlignVCenter | Qt.AlignLeft, label)

        # title + subtitle
        g = index.data(GameRole)
        tf = QFont(option.font)
        tf.setBold(True)
        p.setFont(tf)
        p.setPen(QColor(theme.TEXT))
        ty = tr.bottom() + int(8 * k)
        title_rect = QRect(r.x() + pad + 2, ty, r.width() - 2 * pad - 4, QFontMetrics(tf).height())
        p.drawText(title_rect, Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(tf).elidedText(index.data(Qt.DisplayRole), Qt.ElideRight, title_rect.width()))
        sf = QFont(option.font)
        sf.setPointSizeF(option.font.pointSizeF() * 0.88)
        p.setFont(sf)
        p.setPen(QColor(theme.TEXT_FAINT))
        sub = g.system.name
        if g.is_multidisc:
            sub += f" · {len(g.discs)} discs"
        if g.serial:
            sub += f" · {g.serial}"
        sub_rect = QRect(title_rect.x(), title_rect.bottom() + int(3 * k), title_rect.width(),
                         QFontMetrics(sf).height())
        p.drawText(sub_rect, Qt.AlignLeft | Qt.AlignVCenter,
                   QFontMetrics(sf).elidedText(sub, Qt.ElideRight, sub_rect.width()))
        # left status stripe
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(r.x() + 1, r.y() + 14 * k, 3 * k, r.height() - 28 * k), 1.5 * k, 1.5 * k)
        p.restore()
