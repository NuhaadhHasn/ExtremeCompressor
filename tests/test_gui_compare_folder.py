"""Restore tab: "Compare with a folder…".

The engine half is in test_compare_folder.py. What is pinned here is the surface: the comparison runs off the window's
thread, shows progress, can be stopped, and says its result in the tab itself, in words, with the differing files in
a list. Never a dialog.
"""

from __future__ import annotations

import threading
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtCore import Qt                          # noqa: E402
from PySide6.QtWidgets import QFileDialog, QMessageBox  # noqa: E402

from excmp import compare as cmp                       # noqa: E402
from excmp import engine                               # noqa: E402
from excmp.planner import Profile                      # noqa: E402
from excmp.stages.base import StageContext, StageError  # noqa: E402
from gui.mainwindow import MainWindow                  # noqa: E402
from gui.widgets import extract_tab as et              # noqa: E402


@pytest.fixture
def window(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(et, "_DRAG_TEMP_ROOT", tmp_path / "drag-temp")

    def no_dialogs(*a, **k):
        raise AssertionError("a modal dialog was opened")

    for name in ("exec", "information", "warning", "critical", "question", "about"):
        monkeypatch.setattr(QMessageBox, name, no_dialogs)
    win = MainWindow()
    qtbot.addWidget(win)
    yield win
    win.extract_tab.stop_compare(wait_ms=5000)
    win.queue.shutdown()


@pytest.fixture
def made(tmp_path):
    src = tmp_path / "photos"
    (src / "sub").mkdir(parents=True)
    (src / "a.txt").write_text("alpha " * 3000, encoding="utf-8")
    (src / "b.bin").write_bytes(bytes((i * 97 + 3) % 256 for i in range(20_000)))
    (src / "sub" / "c.txt").write_text("gamma " * 2000, encoding="utf-8")
    arc = tmp_path / "photos.excmp"
    engine.compress([src], arc, Profile.FAST, StageContext(temp_dir=tmp_path / "t"))
    return src, arc


def _finish(qtbot, tab):
    qtbot.waitUntil(lambda: not tab.is_comparing(), timeout=30_000)


def _rows(tab) -> list[list[str]]:
    tree = tab.compare_list
    return [[tree.topLevelItem(i).text(c) for c in range(tree.columnCount())]
            for i in range(tree.topLevelItemCount())]


# -- the button ------------------------------------------------------------------------------------------------------

def test_the_button_is_there_and_waits_for_an_archive(window, made):
    tab = window.extract_tab
    assert tab.compare_button.text() == "Compare with a folder…"
    assert not tab.compare_button.isEnabled()
    assert not tab.compare_panel.isVisibleTo(tab)

    tab.set_archive(made[1])
    assert tab.compare_button.isEnabled()
    assert tab.compare_button.accessibleDescription() == tab.compare_button.toolTip() != ""
    assert "nothing is changed" in tab.compare_button.toolTip().lower()


def test_somebody_elses_archive_cannot_be_compared_and_the_button_says_why(window, made, tmp_path):
    foreign = tmp_path / "plain.zip"
    with zipfile.ZipFile(foreign, "w") as zf:
        zf.write(made[0] / "a.txt", "a.txt")
    tab = window.extract_tab
    tab.set_archive(foreign)
    assert not tab.compare_button.isEnabled()
    assert "no saved fingerprints" in tab.compare_button.toolTip()
    assert tab.compare_button.accessibleDescription() == tab.compare_button.toolTip()


# -- the run ---------------------------------------------------------------------------------------------------------

def test_clicking_asks_for_a_folder_and_says_identical_in_the_tab(window, qtbot, made, monkeypatch):
    src, arc = made
    asked = []
    monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                        staticmethod(lambda *a, **k: asked.append(a) or str(src)))
    tab = window.extract_tab
    tab.set_archive(arc)
    tab.compare_button.click()
    assert asked, "the folder picker was not opened"
    _finish(qtbot, tab)

    assert tab.compare_panel.isVisibleTo(tab)
    assert tab.compare_headline.text() == "Identical: all 3 files match."
    assert tab.compare_headline.property("tone") == "ok"
    assert str(src) in tab.compare_detail.text().replace("​", "")       # shown with places it may wrap
    assert "Nothing was changed" in tab.compare_detail.text()
    assert not tab.compare_list.isVisibleTo(tab), "an empty list of differences is not shown"
    assert not tab.compare_progress.isVisibleTo(tab)
    assert tab.compare_button.text() == "Compare with a folder…" and tab.compare_button.isEnabled()


def test_dismissing_the_folder_picker_does_nothing(window, made, monkeypatch):
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: ""))
    tab = window.extract_tab
    tab.set_archive(made[1])
    tab.compare_button.click()
    assert not tab.is_comparing()
    assert not tab.compare_panel.isVisibleTo(tab)


def test_differences_are_said_in_one_sentence_and_listed(window, qtbot, made):
    src, arc = made
    (src / "a.txt").write_text("edited", encoding="utf-8")
    (src / "b.bin").unlink()
    (src / "sub" / "new.txt").write_text("new file", encoding="utf-8")
    tab = window.extract_tab
    tab.set_archive(arc)
    tab.start_compare(src)
    _finish(qtbot, tab)

    assert tab.compare_headline.text() == ("1 file differs, 1 is missing from the folder, "
                                           "1 is only in the folder.")
    assert tab.compare_headline.property("tone") == "warn"
    assert "1 file matches" in tab.compare_detail.text()
    assert tab.compare_list.isVisibleTo(tab)
    rows = {row[0]: row for row in _rows(tab)}
    assert set(rows) == {"photos/a.txt", "photos/b.bin", "photos/sub/new.txt"}
    assert rows["photos/a.txt"][1].startswith("Different")
    assert rows["photos/a.txt"][2] == "17.6 KB" and rows["photos/a.txt"][3] == "6 B"
    assert rows["photos/b.bin"][1] == "Missing from the folder" and rows["photos/b.bin"][3] == "—"
    assert rows["photos/sub/new.txt"][1] == "Only in the folder" and rows["photos/sub/new.txt"][2] == "—"


def test_every_row_and_control_has_words_for_a_screen_reader(window, qtbot, made):
    src, arc = made
    (src / "a.txt").write_text("edited", encoding="utf-8")
    tab = window.extract_tab
    tab.set_archive(arc)
    tab.start_compare(src)
    _finish(qtbot, tab)

    assert tab.compare_list.accessibleName() == "Files that differ"
    assert tab.compare_progress.accessibleName() == "Comparison progress"
    item = tab.compare_list.topLevelItem(0)
    spoken = item.data(0, Qt.ItemDataRole.AccessibleTextRole)
    assert "photos/a.txt" in spoken and "different" in spoken.lower()
    assert "17.6 KB in the archive" in spoken and "6 B in the folder" in spoken
    assert item.toolTip(0) == spoken
    # the result is announced: the panel's accessible description is the sentence itself
    assert tab.compare_panel.accessibleName() == "Comparison with a folder"
    assert tab.compare_panel.accessibleDescription() == tab.compare_headline.text()


def test_a_file_that_could_not_be_read_is_never_called_different(window, qtbot, made, monkeypatch):
    src, arc = made

    def fake(archive, folder, ctx, password=None, **kw):
        return cmp.FolderComparison(
            folder=Path(folder), layout=cmp.INSIDE, files_in_archive=3, archive=Path(archive), same=2, unreadable=1,
            entries=[cmp.CompareEntry("photos/b.bin", cmp.UNREADABLE, 20_000,
                                      detail="in use by another program (or not readable)")])

    monkeypatch.setattr(engine, "compare_folder", fake)
    tab = window.extract_tab
    tab.set_archive(arc)
    tab.start_compare(src)
    _finish(qtbot, tab)
    assert tab.compare_headline.text() == "1 file could not be compared."
    assert "Identical" not in tab.compare_headline.text()
    (row,) = _rows(tab)
    assert row[1] == "Not compared"
    assert "in use by another program" in tab.compare_list.topLevelItem(0).toolTip(0)
    assert "not everything could be compared" in tab.compare_detail.text().lower()


def test_a_long_list_is_cut_and_says_how_many_more(window, qtbot, made, monkeypatch):
    src, arc = made
    for i in range(8):
        (src / f"new{i}.txt").write_text("x", encoding="utf-8")
    monkeypatch.setattr(et, "COMPARE_ROWS", 3)
    tab = window.extract_tab
    tab.set_archive(arc)
    tab.start_compare(src)
    _finish(qtbot, tab)
    assert tab.compare_headline.text() == "8 files are only in the folder."
    assert tab.compare_list.topLevelItemCount() == 3
    assert tab.compare_more.isVisibleTo(tab)
    assert "5 more" in tab.compare_more.text()


# -- off the window's thread, with progress, and it can be stopped -----------------------------------------------------

class _Held:
    """Stands in for the engine: reports progress, then holds until it is cancelled or released."""

    def __init__(self):
        self.thread = None
        self.started = threading.Event()
        self.release = threading.Event()
        self.cancelled = False
        self.result = None

    def __call__(self, archive, folder, ctx, password=None, *, on_progress=None, **kw):
        self.thread = threading.current_thread()
        if on_progress:
            on_progress(5, 10, 500, 1000)
        ctx.progress_cb("compare", 50.0)
        self.started.set()
        while not self.release.is_set():
            if ctx.cancel.wait(0.02):
                self.cancelled = True
                raise StageError("compare: cancelled")
        return self.result or cmp.FolderComparison(folder=Path(folder), layout=cmp.INSIDE, files_in_archive=10,
                                                   archive=Path(archive), same=10)


def test_it_runs_off_the_windows_thread_and_shows_progress(window, qtbot, made, monkeypatch):
    src, arc = made
    held = _Held()
    monkeypatch.setattr(engine, "compare_folder", held)
    tab = window.extract_tab
    tab.set_archive(arc)
    tab.start_compare(src)
    assert tab.is_comparing()
    qtbot.waitUntil(lambda: tab.compare_progress.value() == 50, timeout=10_000)

    assert held.thread is not threading.main_thread()
    assert tab.compare_progress.isVisibleTo(tab)
    assert "5 of 10 files checked" in tab.compare_detail.text()
    assert tab.compare_headline.text().startswith("Comparing with")
    assert tab.compare_button.text() == "Stop comparing"

    held.release.set()
    _finish(qtbot, tab)
    assert tab.compare_headline.text() == "Identical: all 10 files match."


def test_stop_cancels_it_and_says_so(window, qtbot, made, monkeypatch):
    src, arc = made
    held = _Held()
    monkeypatch.setattr(engine, "compare_folder", held)
    tab = window.extract_tab
    tab.set_archive(arc)
    tab.start_compare(src)
    qtbot.waitUntil(held.started.is_set, timeout=10_000)

    tab.compare_button.click()                           # it reads "Stop comparing" now
    _finish(qtbot, tab)
    assert tab.compare_headline.text() == "Comparison stopped. Nothing was changed."
    assert not tab.compare_progress.isVisibleTo(tab)
    assert tab.compare_button.text() == "Compare with a folder…" and tab.compare_button.isEnabled()


def test_a_real_comparison_can_be_cancelled_through_the_engine(window, qtbot, made, monkeypatch):
    """Not the stand-in: the real engine, slowed to one small read at a time, stopped from the button."""
    src, arc = made
    monkeypatch.setattr(cmp, "_CHUNK", 64)
    monkeypatch.setattr(cmp, "_PROGRESS_EVERY_S", 0.0)
    real_read = cmp._Run._advance
    reading = threading.Event()

    def slow(self, n):
        reading.set()
        threading.Event().wait(0.002)
        real_read(self, n)

    monkeypatch.setattr(cmp._Run, "_advance", slow)
    tab = window.extract_tab
    tab.set_archive(arc)
    tab.start_compare(src)
    qtbot.waitUntil(reading.is_set, timeout=10_000)
    tab.stop_compare()
    _finish(qtbot, tab)
    assert tab.compare_headline.text() == "Comparison stopped. Nothing was changed."


def test_choosing_another_archive_drops_the_result_and_ignores_the_old_run(window, qtbot, made, monkeypatch, tmp_path):
    src, arc = made
    other = tmp_path / "other.excmp"
    other.write_bytes(arc.read_bytes())
    held = _Held()
    monkeypatch.setattr(engine, "compare_folder", held)
    tab = window.extract_tab
    tab.set_archive(arc)
    tab.start_compare(src)
    qtbot.waitUntil(held.started.is_set, timeout=10_000)

    tab.set_archive(other)                               # the run in flight is about the old archive
    assert not tab.compare_panel.isVisibleTo(tab)
    _finish(qtbot, tab)
    qtbot.wait(100)
    assert not tab.compare_panel.isVisibleTo(tab), "a result for the previous archive was shown"
    assert tab.compare_button.text() == "Compare with a folder…"


def test_a_failure_is_said_in_the_tab(window, qtbot, made, tmp_path):
    src, arc = made
    tab = window.extract_tab
    tab.set_archive(arc)
    tab.start_compare(tmp_path / "no-such-folder")
    _finish(qtbot, tab)
    assert tab.compare_headline.text().startswith("Could not compare:")
    assert "not a folder" in tab.compare_headline.text()
    assert tab.compare_headline.property("tone") == "danger"
    assert not tab.compare_list.isVisibleTo(tab)


def test_when_it_cannot_tell_which_folder_it_asks_in_the_tab(window, qtbot, tmp_path):
    src = tmp_path / "photos"
    (src / "photos").mkdir(parents=True)
    (src / "photos" / "x.txt").write_text("inner " * 700, encoding="utf-8")
    (src / "top.txt").write_text("outer " * 700, encoding="utf-8")
    arc = tmp_path / "photos.excmp"
    engine.compress([src], arc, Profile.FAST, StageContext(temp_dir=tmp_path / "t"))
    (src / "photos" / "top.txt").write_text("outer " * 700, encoding="utf-8")

    tab = window.extract_tab
    tab.set_archive(arc)
    tab.start_compare(src)
    _finish(qtbot, tab)
    assert "Which folder was archived" in tab.compare_headline.text()
    assert tab.compare_this_button.isVisibleTo(tab) and tab.compare_inner_button.isVisibleTo(tab)
    assert "photos" in tab.compare_inner_button.text()

    tab.compare_this_button.click()
    _finish(qtbot, tab)
    assert tab.compare_headline.text() == "1 file is only in the folder."
    assert not tab.compare_this_button.isVisibleTo(tab)


def test_a_password_protected_archive_asks_for_its_password_first(window, qtbot, tmp_path):
    pytest.importorskip("argon2")
    src = tmp_path / "photos"
    src.mkdir()
    (src / "a.txt").write_text("alpha " * 3000, encoding="utf-8")
    arc = tmp_path / "locked.excmp"
    engine.compress([src], arc, Profile.FAST, StageContext(temp_dir=tmp_path / "t"), password="correct horse")

    tab = window.extract_tab
    tab.set_archive(arc)
    assert tab.compare_button.isEnabled()
    with qtbot.waitSignal(tab.passwordRequired, timeout=5000):
        tab.start_compare(src)
    assert not tab.is_comparing()

    tab.unlock_with("correct horse")
    assert tab.is_comparing()
    _finish(qtbot, tab)
    assert tab.compare_headline.text() == "Identical: the file matches."
    assert tab.current_password() is None, "the password outlived the one comparison it was typed for"


def test_closing_the_window_stops_a_running_comparison(qtbot, made, monkeypatch, tmp_path):
    src, arc = made
    held = _Held()
    monkeypatch.setattr(engine, "compare_folder", held)
    monkeypatch.setattr(et, "_DRAG_TEMP_ROOT", tmp_path / "drag-temp")
    win = MainWindow()
    qtbot.addWidget(win)
    win.show()
    tab = win.extract_tab
    tab.set_archive(arc)
    tab.start_compare(src)
    qtbot.waitUntil(held.started.is_set, timeout=10_000)

    win.close()
    assert held.cancelled, "the window closed and left the comparison reading the disk"
    assert not tab.is_comparing()


def test_the_contents_list_and_its_drag_note_are_untouched_by_a_comparison(window, qtbot, made):
    src, arc = made
    (src / "a.txt").write_text("edited", encoding="utf-8")
    tab = window.extract_tab
    tab.set_archive(arc)
    tab.contents_toggle.setChecked(True)
    before = [tab.contents.topLevelItem(i).text(0) for i in range(tab.contents.topLevelItemCount())]
    assert len(before) == 3
    tab.start_compare(src)
    _finish(qtbot, tab)
    after = [tab.contents.topLevelItem(i).text(0) for i in range(tab.contents.topLevelItemCount())]
    assert after == before
    assert tab.contents.dragEnabled()
    assert "Drag files out" in tab.drag_note.text()


# -- review, 2026-11-30 --------------------------------------------------------------------------------------------------

def test_a_link_in_the_folder_is_listed_in_words(window, qtbot, made, monkeypatch):
    src, arc = made

    def fake(archive, folder, ctx, password=None, **kw):
        return cmp.FolderComparison(
            folder=Path(folder), layout=cmp.INSIDE, files_in_archive=3, archive=Path(archive), same=3, extra_links=1,
            entries=[cmp.CompareEntry("photos/elsewhere", cmp.LINK, detail="a link to another place")])

    monkeypatch.setattr(engine, "compare_folder", fake)
    tab = window.extract_tab
    tab.set_archive(arc)
    tab.start_compare(src)
    _finish(qtbot, tab)
    assert tab.compare_headline.text() == "1 link in the folder was not compared."
    assert tab.compare_headline.property("tone") == "warn"
    (row,) = _rows(tab)
    assert row[0] == "photos/elsewhere" and row[1] == "A link, not followed"
    spoken = tab.compare_list.topLevelItem(0).data(0, Qt.ItemDataRole.AccessibleTextRole)
    assert "links are never followed" in spoken.lower()


def test_the_result_is_announced_to_a_screen_reader(window, qtbot, made, monkeypatch):
    """Nothing moves focus when the answer arrives, so it is sent as an accessibility alert, with the sentence as
    the panel's description for anyone who goes looking."""
    src, arc = made
    said: list[str] = []
    monkeypatch.setattr(et, "_announce", lambda widget: said.append(widget.text()))
    tab = window.extract_tab
    tab.set_archive(arc)
    tab.start_compare(src)
    _finish(qtbot, tab)
    assert said[-1] == "Identical: all 3 files match."
    assert tab.compare_panel.accessibleDescription() == "Identical: all 3 files match."
    assert tab.compare_headline.accessibleDescription() != ""

    tab.start_compare(src.parent / "no-such-folder")
    _finish(qtbot, tab)
    assert said[-1].startswith("Could not compare:")


def test_announcing_does_not_need_a_screen_reader_to_be_there(window):
    et._announce(window.extract_tab.compare_headline)        # must simply not raise


def test_stop_stays_pressed_until_the_comparison_has_stopped(window, qtbot, made, monkeypatch):
    """Stop disables the button until the worker has really stopped. Typing in a field re-checks every button, and
    used to switch this one back on."""
    src, arc = made
    held = _Held()
    monkeypatch.setattr(engine, "compare_folder", held)
    release = threading.Event()
    real_call = held.__call__

    def slow_to_stop(archive, folder, ctx, password=None, **kw):
        try:
            return real_call(archive, folder, ctx, password, **kw)
        finally:
            release.wait(5)                                  # cancelled, but not gone yet

    monkeypatch.setattr(engine, "compare_folder", slow_to_stop)
    tab = window.extract_tab
    tab.set_archive(arc)
    tab.start_compare(src)
    qtbot.waitUntil(held.started.is_set, timeout=10_000)
    tab.compare_button.click()
    assert not tab.compare_button.isEnabled()
    tab.dest_edit.setText(str(src.parent / "somewhere else"))        # runs the tab's validation
    assert not tab.compare_button.isEnabled(), "validation switched Stop back on while it was still stopping"
    release.set()
    _finish(qtbot, tab)
    assert tab.compare_button.isEnabled() and tab.compare_button.text() == "Compare with a folder…"


def test_a_password_asked_for_one_archive_never_starts_a_comparison_of_another(window, qtbot, tmp_path, made):
    """Waiting for a password, the Archive field is retyped to another protected archive. The password that then
    arrives must not compare the NEW archive with the folder chosen for the OLD one."""
    pytest.importorskip("argon2")
    src, _plain = made
    locked = []
    for name in ("one", "two"):
        arc = tmp_path / f"{name}.excmp"
        engine.compress([src], arc, Profile.FAST, StageContext(temp_dir=tmp_path / "t"), password="correct horse")
        locked.append(arc)
    tab = window.extract_tab
    tab.set_archive(locked[0])
    with qtbot.waitSignal(tab.passwordRequired, timeout=5000):
        tab.start_compare(src)

    tab.archive_edit.setText(str(locked[1]))                 # typed, not chosen: set_archive is not called
    tab.unlock_with("correct horse")
    assert not tab.is_comparing(), "the old folder was compared with the newly typed archive"
    assert not tab.compare_panel.isVisibleTo(tab)
