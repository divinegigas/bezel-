import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture
def qapp():
    from ra2_launcher.gui import theme
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    theme.apply(app)
    return app


def _wait(qapp, cond, ms=5000):
    from PySide6.QtCore import QThreadPool
    import time
    end = time.time() + ms / 1000
    while time.time() < end and not cond():
        qapp.processEvents()
        QThreadPool.globalInstance().waitForDone(20)
    qapp.processEvents()
    return cond()


def test_setup_then_play_page(qapp, home, steam_game, fake_engine):
    from ra2_launcher.gui.main_window import MainWindow
    from ra2_launcher.settings import Settings
    s = Settings(engine=str(fake_engine))
    s.save()
    w = MainWindow(Settings.load())
    assert w.pages.currentIndex() == 0
    assert _wait(qapp, lambda: w.import_btn.isEnabled())
    assert w.chosen_source == steam_game
    w.do_import_game()
    assert _wait(qapp, lambda: w.pages.currentIndex() == 1 and not w.busy)
    assert w.mod_box.currentText() == "Original"
    w.play()
    assert w.proc is not None
    assert _wait(qapp, lambda: (w._check_game(), w.proc is None)[1])
    assert w.play_btn.isEnabled() and not w.log_box.isVisibleTo(w)


def test_failed_launch_shows_log(qapp, home, steam_game, fake_engine, monkeypatch):
    from ra2_launcher import core
    from ra2_launcher.gui.main_window import MainWindow
    from ra2_launcher.settings import Settings
    monkeypatch.setenv("FAKE_EXIT", "2")
    s = Settings(engine=str(fake_engine))
    core.import_game(s, steam_game)
    w = MainWindow(Settings.load())
    assert w.pages.currentIndex() == 1
    w.play()
    assert _wait(qapp, lambda: (w._check_game(), w.proc is None)[1])
    assert w.log_box.isVisibleTo(w) and "args: --no-mod" in w.log.toPlainText()
