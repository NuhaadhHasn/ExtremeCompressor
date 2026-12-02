"""The adversarial review of the Explorer submenu's window half: each test here failed before its fix.

* "Compress to an .excmp here" merged requests that had nothing to do with each other: the merge
  lasted as long as the first request's ANALYSIS, so a second right-click in another folder joined
  it, and a folder followed by its parent gave an archive written inside its own input with the
  folder in it twice.
* A right-click changed jobs that were already queued: the worker threads and the temporary folder
  were queue-wide and read when a job STARTED.
* The Activity row called 7-Zip's test of somebody else's archive "verify".

The queue is paused in most of these, so no job runs and nothing is written outside ``tmp_path``.
"""

from __future__ import annotations

import threading
import time
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtCore import QRunnable                                  # noqa: E402
from PySide6.QtWidgets import QDialog, QMessageBox                    # noqa: E402

import gui.queue_manager as QM                                        # noqa: E402
from excmp import engine                                              # noqa: E402
from excmp import intake as I                                         # noqa: E402
from excmp.planner import Profile                                     # noqa: E402
from excmp.stages.base import StageContext                            # noqa: E402
from gui.mainwindow import MainWindow                                 # noqa: E402
from gui.models import JobKind                                        # noqa: E402
from gui.queue_manager import QueueManager                            # noqa: E402


@pytest.fixture
def win(qtbot, monkeypatch):
    popped = []
    monkeypatch.setattr(QMessageBox, "exec", lambda *a, **k: popped.append("QMessageBox") or 0)
    monkeypatch.setattr(QDialog, "exec", lambda *a, **k: popped.append("QDialog") or 0)
    w = MainWindow()
    qtbot.addWidget(w)

    class _Quiet:
        def notify(self, *a):
            return True
    w._notifier = _Quiet()
    w.queue.pause()
    yield w
    w.queue.shutdown()
    assert popped == []


def _send(win, action, *paths):
    win.handle_intake(I.Intake(action, tuple(Path(p) for p in paths)))


def _slow_analysis(monkeypatch, seconds):
    real = QM.analyze_file

    def slow(file, root):
        time.sleep(seconds)
        return real(file, root)
    monkeypatch.setattr(QM, "analyze_file", slow)


def _held_analysis(monkeypatch) -> threading.Event:
    """Every analysis waits until the test sets the returned event. For tests whose point is "the
    analysis is still running when ...": a sleep makes that a race against the event loop."""
    real, gate = QM.analyze_file, threading.Event()

    def held(file, root):
        gate.wait(120)
        return real(file, root)
    monkeypatch.setattr(QM, "analyze_file", held)
    return gate


def _folder(path: Path, text="x") -> Path:
    path.mkdir(parents=True)
    (path / "f.txt").write_text(text * 2000)
    return path


def _settled(win, qtbot, n):
    """``n`` jobs are queued and the quick compression has nothing left to do."""
    qtbot.waitUntil(lambda: len(win.queue.jobs) == n and not win._quick_start and not win._quick_waiting
                    and win._analyses_out == 0, timeout=120_000)
    qtbot.wait(win.quick_quiet_ms + 400)                     # ... and nothing else follows
    assert len(win.queue.jobs) == n
    return win.queue.jobs


# -- 4. requests that have nothing to do with each other stay apart -------------------------------------

def test_two_unrelated_quick_compressions_stay_two_archives_however_long_the_analysis(qtbot, win, tmp_path, monkeypatch):
    """Folder A is slow to analyse. Well after the quiet period, and in ANOTHER folder, B is clicked.
    It used to join A: one ``Alpha.excmp`` holding both, written beside Alpha."""
    gate = _held_analysis(monkeypatch)
    a = _folder(tmp_path / "work" / "Alpha", "a")
    b = _folder(tmp_path / "elsewhere" / "deep" / "Beta", "b")
    win.quick_quiet_ms = 100
    _send(win, "compress-here", a)
    qtbot.waitUntil(lambda: not win._quick_timer.isActive(), timeout=30_000)   # the quiet period is over,
    assert win.queue.jobs == [] and win._quick_start                           # and A is still being analysed
    _send(win, "compress-here", b)
    gate.set()
    first, second = _settled(win, qtbot, 2)
    assert (first.inputs, first.out_path) == ([a], a.parent / "Alpha.excmp")
    assert (second.inputs, second.out_path) == ([b], b.parent / "Beta.excmp")
    assert win._pending == []


def test_the_same_folder_clicked_again_later_is_a_second_request_not_a_bigger_first_one(qtbot, win, tmp_path, monkeypatch):
    """Same parent, but long after the quiet period: a new click, so its own archive."""
    gate = _held_analysis(monkeypatch)
    a = _folder(tmp_path / "Alpha", "a")
    b = _folder(tmp_path / "Beta", "b")
    win.quick_quiet_ms = 100
    _send(win, "compress-here", a)
    qtbot.waitUntil(lambda: not win._quick_timer.isActive(), timeout=30_000)
    assert win.queue.jobs == [] and win._quick_start
    _send(win, "compress-here", b)
    gate.set()
    first, second = _settled(win, qtbot, 2)
    assert (first.inputs, second.inputs) == ([a], [b])
    assert (first.out_path.name, second.out_path.name) == ("Alpha.excmp", "Beta.excmp")


def test_items_from_one_folder_within_the_quiet_period_are_one_archive(qtbot, win, tmp_path):
    """No clock in this test decides the outcome: the quiet period is a minute while the items
    arrive (a stalled event loop cannot outlast it), and is then ended by hand."""
    a = _folder(tmp_path / "Alpha", "a")
    b = _folder(tmp_path / "Beta", "b")
    win.quick_quiet_ms = 60_000
    _send(win, "compress-here", a)
    qtbot.wait(300)
    assert win._quick_timer.isActive() and win.queue.jobs == []
    _send(win, "compress-here", b)
    win.quick_quiet_ms = 100
    win._quick_timer.start(0)                                # the quiet period ends now
    (job,) = _settled(win, qtbot, 1)
    assert job.inputs == [a, b] and job.out_path == tmp_path / "Alpha.excmp"


def test_items_from_two_folders_in_one_hand_over_are_two_archives(qtbot, win, tmp_path):
    """A search result or a library can select items from different folders at once."""
    a = _folder(tmp_path / "one" / "Alpha", "a")
    b = _folder(tmp_path / "two" / "Beta", "b")
    win.quick_quiet_ms = 200
    _send(win, "compress-here", a, b)
    first, second = _settled(win, qtbot, 2)
    assert (first.inputs, first.out_path) == ([a], a.parent / "Alpha.excmp")
    assert (second.inputs, second.out_path) == ([b], b.parent / "Beta.excmp")


def test_a_folder_and_then_its_parent_never_write_an_archive_inside_its_own_input(qtbot, win, tmp_path, monkeypatch):
    """It gave ``Projects\\site.excmp`` INSIDE Projects, with ``site`` in it twice (once by itself and
    once as part of Projects)."""
    _slow_analysis(monkeypatch, 0.5)
    parent = tmp_path / "Projects"
    child = _folder(parent / "site")
    win.quick_quiet_ms = 1000
    _send(win, "compress-here", child)
    qtbot.wait(200)                                          # inside the quiet period, but another folder
    _send(win, "compress-here", parent)
    first, second = _settled(win, qtbot, 2)
    assert (first.inputs, first.out_path) == ([child], parent / "site.excmp")
    assert (second.inputs, second.out_path) == ([parent], tmp_path / "Projects.excmp")
    for job in (first, second):
        assert not any(inp == job.out_path.parent or inp in job.out_path.parents for inp in job.inputs)


def test_an_item_with_no_folder_beside_it_is_not_started_and_the_window_says_why(qtbot, win, tmp_path):
    """A whole drive has nothing "beside" it: the archive would have to be written inside its own
    input. Nothing starts, the item is dropped, and the banner says so and what to do instead."""
    drive = Path(tmp_path.anchor)
    assert win._quick_output_for([drive]) is None
    assert win._quick_output_for([tmp_path / "a.txt"]) == tmp_path / "a.excmp"
    item = tmp_path / "notes.txt"
    item.write_text("n" * 4000)
    win.quick_quiet_ms = 0
    win._quick_output_for = lambda inputs: None              # stands in for the drive: analysing C:\ is no test
    with qtbot.waitSignal(win.analysisFinished, timeout=120_000):
        _send(win, "compress-here", item)
    qtbot.wait(200)
    assert win.queue.jobs == [] and win._pending == []       # dropped: nothing later is mixed into it
    assert "Nothing was started" in win.banner.text() and "inside" in win.banner.text()
    assert "notes.txt" in win.banner.text()
    assert win.tabs.currentWidget() is win._scroll


def test_a_request_that_waited_does_not_start_into_something_the_person_is_now_choosing(qtbot, win, tmp_path, monkeypatch):
    """B waits for A. Before A's analysis ends the person drops a file on the Compress tab, which
    calls A's start off. B must then join what is waiting, not start by itself."""
    _slow_analysis(monkeypatch, 1.0)
    a = _folder(tmp_path / "one" / "Alpha", "a")
    b = _folder(tmp_path / "two" / "Beta", "b")
    dropped = tmp_path / "dropped.txt"
    dropped.write_text("d" * 3000)
    win.quick_quiet_ms = 200
    _send(win, "compress-here", a)
    _send(win, "compress-here", b)
    assert win._quick_waiting
    win.add_paths([dropped])
    qtbot.waitUntil(lambda: win._analyses_out == 0 and not win._quick_waiting, timeout=120_000)
    qtbot.wait(600)
    assert win.queue.jobs == []
    assert win._pending == [a, dropped, b]
    assert "Nothing was started" in win.banner.text()


# -- 8. a job keeps the threads and the temporary folder it was queued with -----------------------------

class _Recorder(QRunnable):
    seen: list = []

    def __init__(self, job, signals, temp_dir, *rest) -> None:
        super().__init__()
        type(self).seen.append((job.id, Path(temp_dir), rest[-1]))
        self.ctx = StageContext(temp_dir=Path(temp_dir))     # what the queue's cancel reaches for

    def run(self) -> None:
        pass


def test_a_queued_job_keeps_its_own_threads_and_temp_folder(qtbot, tmp_path, monkeypatch):
    _Recorder.seen = []
    for name in ("CompressWorker", "ExtractWorker", "VerifyWorker"):
        monkeypatch.setattr(QM, name, _Recorder)
    queue = QueueManager(tmp_path / "t0", {})
    queue.pause()
    queue.temp_dir, queue.threads = tmp_path / "first-temp", 1
    first = queue.add_compress([tmp_path / "a"], tmp_path / "a.excmp", Profile("fast"))
    queue.temp_dir, queue.threads = tmp_path / "second-temp", 4          # what a later request sets
    second = queue.add_extract(tmp_path / "b.zip", tmp_path)
    assert (first.temp_dir, first.threads) == (tmp_path / "first-temp", 1)
    assert (second.temp_dir, second.threads) == (tmp_path / "second-temp", 4)
    queue.resume()
    assert _Recorder.seen == [(first.id, tmp_path / "first-temp", 1)]    # started with ITS values, not the latest
    queue.shutdown(wait_ms=100)


def test_a_right_click_does_not_change_the_threads_of_a_job_already_queued(qtbot, win, tmp_path):
    first, second = tmp_path / "first.txt", tmp_path / "second.txt"
    first.write_text("f" * 5000)
    second.write_text("s" * 5000)
    win.quick_quiet_ms = 0
    win.advanced_panel.threads.setValue(1)                   # a one-off for THIS job
    with qtbot.waitSignal(win.analysisFinished, timeout=120_000):
        win.add_paths([first])
    win.start_compression()
    _send(win, "compress-here", second)
    one, two = _settled(win, qtbot, 2)
    assert one.threads == 1
    assert two.threads == win.settings_tab.threads.value()   # the quick one: Settings, never Advanced
    assert one.temp_dir is not None and two.temp_dir is not None


# -- 9. the Activity row says what the check is ----------------------------------------------------------

def test_the_activity_row_says_test_for_an_archive_with_no_ledger_and_verify_for_ours(qtbot, win, tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.txt").write_text("hello")
    ours = tmp_path / "ours.excmp"
    engine.compress([src], ours, Profile("fast"), StageContext(temp_dir=tmp_path / "tmp"))
    foreign = tmp_path / "theirs.zip"
    with zipfile.ZipFile(foreign, "w") as z:
        z.writestr("a.txt", "x")
    _send(win, "test", foreign)
    _send(win, "test", ours)
    rows = [win.queue_table.topLevelItem(i).text(0) for i in range(2)]
    assert [j.kind for j in win.queue.jobs] == [JobKind.VERIFY, JobKind.VERIFY]
    assert "theirs.zip" in rows[0] and "\ntest" in rows[0] and "verify" not in rows[0]
    assert "ours.excmp" in rows[1] and "\nverify" in rows[1]
