"""GUI smoke tests (offscreen Qt). Skipped when PySide6 isn't installed."""
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from bezel_builder.gui.library import GameRole, SystemRole  # noqa: E402


@pytest.fixture(scope="module")
def qapp():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication(["test"])


def wait(qapp, cond, timeout=20):
    end = time.time() + timeout
    while time.time() < end:
        qapp.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture
def window(qapp, engine):
    from bezel_builder.gui import theme
    from bezel_builder.gui.main_window import MainWindow
    theme.apply(qapp, False)
    w = MainWindow(engine)
    w.resize(1400, 900)
    w.show()
    assert wait(qapp, lambda: not w.busy and w.model.games)
    yield w
    w.close()


def test_library_loads_and_filters(qapp, window):
    w = window
    assert w.proxy.rowCount() == len(w.engine.games) == 15
    assert w.system_list.count() == 4                      # All + psx, snes, gba
    w.system_list.setCurrentRow(1)
    assert w.proxy.rowCount() == 7
    assert {w.proxy.index(r, 0).data(SystemRole) for r in range(7)} == {"psx"}
    w.system_list.setCurrentRow(0)
    w.chips["exact"].setChecked(False)
    w.chips["normalized"].setChecked(False)
    cats = {w.engine.matches[w.proxy.index(r, 0).data(GameRole).key].category for r in range(w.proxy.rowCount())}
    assert cats <= {"fuzzy", "fallback", "none"}
    for b in w.chips.values():
        b.setChecked(True)
    w.low_only.setChecked(True)
    assert 0 < w.proxy.rowCount() < 15
    w.low_only.setChecked(False)
    w.search.setText("final fantasy")
    w._filters_changed()
    assert w.proxy.rowCount() == 1


def test_detail_manual_choice(qapp, window):
    w = window
    g = next(g for g in w.engine.games if g.title == "My Homebrew Demo")
    row = next(r for r in range(w.proxy.rowCount()) if w.proxy.index(r, 0).data(GameRole).key == g.key)
    w.grid.setCurrentIndex(w.proxy.index(row, 0))
    assert w.detail.game is g
    assert w.engine.matches[g.key].category == "fallback"
    # pick the first non-system alternative and use it
    from bezel_builder.gui.detail import ENTRY_ROLE
    for i in range(w.detail.alts.count()):
        e = w.detail.alts.item(i).data(ENTRY_ROLE)
        if e is not None and not e.is_system:
            w.detail.alts.setCurrentRow(i)
            break
    w.detail._use_selected()
    m = w.engine.matches[g.key]
    assert m.status == "manual" and not m.entry.is_system
    assert g.key in w.engine.settings.choices
    assert wait(qapp, lambda: w.detail.preview._img is not None)
    w.detail._set_none()
    assert w.engine.matches[g.key].category == "none"
    w.detail._reset_auto()
    assert w.engine.matches[g.key].category == "fallback" and g.key not in w.engine.settings.choices


def test_large_text_builds(qapp, engine):
    from bezel_builder.gui import theme
    from bezel_builder.gui.main_window import MainWindow
    engine.settings.large_text = True
    theme.apply(qapp, True)
    w = MainWindow(engine)
    assert w.delegate.card_size().width() > 300
    w.close()
    theme.apply(qapp, False)


def test_empty_filter_state_and_clear(qapp, window):
    w = window
    w.search.setText("no such game zzzz")
    w._filters_changed()
    assert w.proxy.rowCount() == 0 and w.stack.currentWidget() is w.empty
    w.empty.button.click()
    assert w.search.text() == "" and w.proxy.rowCount() == 15 and w.stack.currentWidget() is w.grid


def test_chip_counts(qapp, window):
    w = window
    exact = sum(1 for m in w.engine.matches.values() if m.category == "exact")
    assert w.chips["exact"].text().split()[-1] == str(exact)


def test_preview_first_then_confirm(qapp, window):
    from bezel_builder.gui.detail import ENTRY_ROLE
    w = window
    g = next(g for g in w.engine.games if g.title == "Crash Bandicoot (USA)")
    row = next(r for r in range(w.proxy.rowCount()) if w.proxy.index(r, 0).data(GameRole).key == g.key)
    w.grid.setCurrentIndex(w.proxy.index(row, 0))
    before = w.engine.matches[g.key].entry
    alt_row = next(i for i in range(1, w.detail.alts.count()) if w.detail.alts.item(i).data(ENTRY_ROLE))
    w.detail.alts.setCurrentRow(alt_row)
    assert w.detail.action_bar.isVisibleTo(w.detail)            # previewing, not applied
    assert w.engine.matches[g.key].entry == before and g.key not in w.engine.settings.choices
    w.detail._cancel_preview()
    assert not w.detail.action_bar.isVisibleTo(w.detail)
    w.detail.alts.setCurrentRow(alt_row)
    w.detail._use_selected()
    assert w.engine.matches[g.key].status == "manual"
    assert not w.detail.action_bar.isVisibleTo(w.detail)


def test_applied_badge_after_apply(qapp, window):
    from bezel_builder.gui.library import AppliedRole
    w = window
    w.engine.apply(w.engine.plan())
    w.model.refresh_all()
    applied = [w.proxy.index(r, 0).data(AppliedRole) for r in range(w.proxy.rowCount())]
    assert any(applied) and not all(applied)                     # GBA game: no core, never applied
    w.engine.undo_all()
    w.model.refresh_all()
    assert not any(w.proxy.index(r, 0).data(AppliedRole) for r in range(w.proxy.rowCount()))


def test_updated_toast_once(qapp, window, monkeypatch):
    from bezel_builder import __version__
    w = window
    w.engine.settings.last_seen_version = "0.0.1"
    w._announce_update()
    assert w.toast.isVisible() and __version__ in w.toast.title.text() and w.toast.action.isVisibleTo(w.toast)
    w.toast.hide()
    w._announce_update()                      # second launch: nothing to announce
    assert not w.toast.isVisible() and w.engine.settings.last_seen_version == __version__


def test_multi_select_bulk_no_bezel(qapp, window):
    from PySide6.QtCore import QItemSelectionModel
    w = window
    sm = w.grid.selectionModel()
    rows = [r for r in range(w.proxy.rowCount()) if w.proxy.index(r, 0).data(GameRole).system.key == "psx"][:3]
    sm.clearSelection()
    for r in rows:
        sm.select(w.proxy.index(r, 0), QItemSelectionModel.Select)
    qapp.processEvents()
    assert w.detail.bulk.isVisibleTo(w.detail) and "3 games selected" in w.detail.bulk_title.text()
    games = w._selected_games()
    w.detail.bulk_none.click()
    assert all(w.engine.matches[g.key].category == "none" for g in games)
    w._bulk(games, none=False)
    assert all(g.key not in w.engine.settings.choices for g in games)


def test_system_toggle_off_and_on(qapp, window):
    w = window
    row = next(i for i in range(w.system_list.count()) if w.system_list.item(i).data(0x0100) == "snes")
    w.system_list.setCurrentRow(row)
    assert w.btn_system_toggle.isVisibleTo(w) and "Turn off bezels for Super Nintendo" in w.btn_system_toggle.text()
    w.btn_system_toggle.click()
    assert "snes" in w.engine.settings.no_bezel_systems
    snes = [g for g in w.engine.games if g.system.key == "snes"]
    psx = [g for g in w.engine.games if g.system.key == "psx"]
    assert all(w.engine.matches[g.key].category == "none" for g in snes)
    assert any(w.engine.matches[g.key].entry for g in psx)                    # other systems untouched
    item = next(w.system_list.item(i) for i in range(w.system_list.count())
                if w.system_list.item(i).data(0x0100) == "snes")
    assert item.data(0x0101) == "off"
    assert "back on" in w.btn_system_toggle.text()
    w.btn_system_toggle.click()
    assert "snes" not in w.engine.settings.no_bezel_systems
    assert any(w.engine.matches[g.key].entry for g in snes)


def test_apply_enabled_to_remove_installed(qapp, window):
    w = window
    w.engine.apply(w.engine.plan())
    w.model.refresh_all()
    row = next(i for i in range(w.system_list.count()) if w.system_list.item(i).data(0x0100) == "snes")
    w.system_list.setCurrentRow(row)
    w.btn_system_toggle.click()
    assert w.btn_apply.isEnabled() and "Apply changes" in w.btn_apply.text()
    w.engine.undo_all()
