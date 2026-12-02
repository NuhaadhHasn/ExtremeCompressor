"""The third adversarial review of the Explorer submenu's window half: each test here failed before its fix.

* The Restore tab reported an Explorer job's result under whatever archive the tab happened to show:
  "2 hash(es) verified byte-identical" under somebody else's zip.
* A password question could vanish without a word: another message took its text and left the field,
  and "Keep it running" dropped it, with every archive waiting behind it, for good.
* Cancel, pressed while a finished restore was being put in place, reported "cancelled" and never
  mentioned the complete restore sitting in its private folder.
* A password-protected zip, 7z or rar from the menu was a dead end: it failed and never asked.
* A quick compression that was called off, and an empty password, said nothing.

Everything is under ``tmp_path``. No test here makes a Windows device-name file.
"""

from __future__ import annotations

import subprocess
import threading
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox      # noqa: E402

from excmp import engine                                              # noqa: E402
from excmp import intake as I                                         # noqa: E402
from excmp.planner import Profile                                     # noqa: E402
from excmp.stages.base import StageContext                            # noqa: E402
from excmp.tools import find_tools                                    # noqa: E402
from gui.mainwindow import MainWindow                                 # noqa: E402
from gui.models import JobKind, JobState                              # noqa: E402
from gui.queue_manager import QueueManager                            # noqa: E402
from gui.widgets.banner import Banner                                 # noqa: E402

needs_7z = pytest.mark.skipif(find_tools().get("7z") is None, reason="7-Zip is not installed here")
PASSWORD = "correct horse battery staple"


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
    yield w
    w._force_close = True
    w.queue.shutdown()
    assert popped == []


def _send(win, action, *paths):
    win.handle_intake(I.Intake(action, tuple(Path(p) for p in paths)))


def _ours(tmp_path, where: Path, name="one", tree=None, password=None) -> Path:
    src = tmp_path / f"src-{name}"
    for rel, text in (tree or {"proj/a.txt": "hello"}).items():
        target = src / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    where.mkdir(parents=True, exist_ok=True)
    archive = where / f"{name}.excmp"
    engine.compress(sorted(src.iterdir()), archive, Profile("fast"), StageContext(temp_dir=tmp_path / "tmp"),
                    **({"password": password} if password else {}))
    return archive


def _done(win, qtbot, n):
    qtbot.waitUntil(lambda: len(win.queue.jobs) == n and all(j.state.is_terminal for j in win.queue.jobs),
                    timeout=180_000)
    return win.queue.jobs


# -- 3. the Restore tab speaks only about its own archive, and only about jobs started from it -------------

def test_an_explorer_job_does_not_report_its_result_under_another_archive_on_the_restore_tab(qtbot, win, tmp_path):
    """someones.zip was on the tab; an .excmp was extracted from Explorer; the tab then read "Restored 2
    file(s); 2 hash(es) verified byte-identical" - a checked restore, said of an archive with no ledger."""
    ours = _ours(tmp_path, tmp_path / "dl", "mine", {"proj/a.txt": "x", "proj/b.txt": "y"})
    foreign = tmp_path / "elsewhere" / "someones.zip"
    foreign.parent.mkdir()
    with zipfile.ZipFile(foreign, "w") as z:
        z.writestr("q.txt", "q")
    _send(win, "extract", foreign)                           # "Extract…": the tab shows someones.zip
    tab = win.extract_tab
    before = tab.status.text()
    assert "no saved fingerprints" in before
    _send(win, "extract-here", ours)
    (job,) = _done(win, qtbot, 1)
    assert job.state is JobState.DONE, job.error
    assert Path(tab.archive_edit.text()) == foreign
    assert tab.status.text() == before
    assert "verified" not in tab.status.text() and not tab.progress.isVisibleTo(tab)
    assert win.results.hero.text() == "Restored 2 files"     # the result is said where it belongs


def test_an_explorer_job_on_the_very_archive_the_tab_shows_is_not_reported_there_either(qtbot, win, tmp_path):
    """Same archive, but not started from the tab: the tab's "Restore to" is not where it went."""
    ours = _ours(tmp_path, tmp_path / "dl")
    _send(win, "extract", ours)
    tab = win.extract_tab
    before = tab.status.text()
    _send(win, "extract-to-folder", ours)
    _done(win, qtbot, 1)
    assert tab.status.text() == before


def test_a_failed_explorer_job_does_not_write_restore_failed_under_another_archive(qtbot, win, tmp_path):
    shown = _ours(tmp_path, tmp_path / "dl")
    junk = tmp_path / "other" / "junk.excmp"
    junk.parent.mkdir()
    junk.write_bytes(b"not an archive")
    _send(win, "extract", shown)
    before = win.extract_tab.status.text()
    _send(win, "extract-here", junk)
    (job,) = _done(win, qtbot, 1)
    assert job.state is JobState.FAILED
    assert win.extract_tab.status.text() == before


def test_a_restore_started_from_the_tab_is_still_reported_on_the_tab(qtbot, win, tmp_path):
    ours = _ours(tmp_path, tmp_path / "dl")
    tab = win.extract_tab
    tab.set_archive(ours)
    tab.dest_edit.setText(str(tmp_path / "out"))
    tab.start_button.click()
    _done(win, qtbot, 1)
    assert "Restored 1 file(s); 1 hash(es) verified byte-identical" in tab.status.text()


# -- 4. a password question is never lost without a word ------------------------------------------------------

def test_a_line_shown_over_a_question_keeps_the_question_whole(qtbot):
    """"Not found: gone.zip", with a password box under it and no Unlock button: the text was replaced,
    the field and the callback were not."""
    banner = Banner()
    qtbot.addWidget(banner)
    got = []
    banner.ask_secret("locked.excmp is password-protected. Enter its password to continue.", "Unlock", got.append)
    banner.show_message("Not found: gone.zip", tone="warn")
    assert banner.has_secret_field() and banner.action_labels() == ["Unlock"]
    assert "Not found: gone.zip" in banner.text() and "locked.excmp is password-protected" in banner.text()
    banner.show_message("Not found: other.zip", tone="warn")              # a second line replaces the first only
    assert "gone.zip" not in banner.text() and "locked.excmp is password-protected" in banner.text()
    banner.submit_secret("pw")
    assert got == ["pw"]


def test_a_message_with_buttons_of_its_own_pushes_the_question_out_and_says_so(qtbot):
    banner = Banner()
    qtbot.addWidget(banner)
    events = []
    banner.displaced.connect(lambda: events.append("displaced"))
    banner.dismissed.connect(lambda: events.append("dismissed"))
    banner.hidden.connect(lambda: events.append("hidden"))
    banner.ask_secret("question", "Unlock", lambda pw: events.append(("answered", pw)))
    banner.show_message("A job is still running.", tone="warn", actions=[("Keep it running", banner.hide_banner)])
    assert events == ["displaced"] and not banner.has_secret_field()
    assert banner.action_labels() == ["Keep it running"] and banner.secret_text() == ""
    banner.trigger("Keep it running")
    assert events == ["displaced", "hidden"]


def test_hiding_the_banner_under_a_question_is_reported_and_closing_it_is_a_dismissal(qtbot):
    banner = Banner()
    qtbot.addWidget(banner)
    events = []
    banner.displaced.connect(lambda: events.append("displaced"))
    banner.dismissed.connect(lambda: events.append("dismissed"))
    banner.ask_secret("question", "Unlock", lambda pw: None)
    banner.hide_banner()                                     # some code tidying the strip, not the person
    assert events == ["displaced"]
    banner.ask_secret("question", "Unlock", lambda pw: None)
    banner._on_dismiss()                                     # the person pressed the X
    assert events == ["displaced", "dismissed"]


def test_a_second_question_does_not_silently_replace_the_first(qtbot):
    banner = Banner()
    qtbot.addWidget(banner)
    events = []
    banner.displaced.connect(lambda: events.append("displaced"))
    banner.ask_secret("first", "Unlock", lambda pw: events.append(("first", pw)))
    banner.ask_secret("second", "Unlock", lambda pw: events.append(("second", pw)))
    assert events == ["displaced"] and banner.text() == "second"
    banner.submit_secret("pw")
    assert events == ["displaced", ("second", "pw")]


def test_close_then_keep_it_running_brings_the_question_back_and_then_the_next_one(qtbot, win, tmp_path, monkeypatch):
    """The X by accident, while a job runs: "A job is still running…". "Keep it running" dropped the
    question; locked1 was forgotten and locked2 stayed in the waiting list for ever."""
    dl = tmp_path / "dl"
    first = _ours(tmp_path, dl, "locked1", password=PASSWORD)
    second = _ours(tmp_path, dl, "locked2", password=PASSWORD)
    win.queue.pause()
    _send(win, "extract-here", first)
    _send(win, "extract-to-folder", second)
    assert first.name in win.banner.text() and win.banner.has_secret_field()
    monkeypatch.setattr(QueueManager, "is_busy", property(lambda self: True))    # some job is running
    win.close()
    assert "still running" in win.banner.text() and not win.banner.has_secret_field()
    win.banner.trigger("Keep it running")
    monkeypatch.undo()
    qtbot.waitUntil(lambda: win.banner.has_secret_field(), timeout=5000)
    assert first.name in win.banner.text()                   # the same question again
    win.banner.submit_secret(PASSWORD)
    qtbot.waitUntil(lambda: win.banner.has_secret_field() and second.name in win.banner.text(), timeout=5000)
    win.banner.submit_secret(PASSWORD)
    qtbot.waitUntil(lambda: len(win.queue.jobs) == 2, timeout=5000)
    assert [(j.inputs[0], j.dest_mode) for j in win.queue.jobs] == [(first, "here"), (second, "folder")]
    assert win._locked_waiting == []


def test_a_not_found_line_does_not_cost_the_question_its_button(qtbot, win, tmp_path):
    first = _ours(tmp_path, tmp_path / "dl", "locked1", password=PASSWORD)
    win.queue.pause()
    _send(win, "extract-here", first)
    _send(win, "test", tmp_path / "dl" / "gone.zip")         # a third selected item, just moved away
    assert "gone.zip" in win.banner.text() and first.name in win.banner.text()
    assert win.banner.has_secret_field() and win.banner.action_labels() == ["Unlock"]
    win.banner.submit_secret(PASSWORD)
    (job,) = win.queue.jobs
    assert (job.inputs[0], job.dest_mode, job.password) == (first, "here", PASSWORD)


def test_a_question_from_the_restore_tab_does_not_lose_the_one_from_explorer(qtbot, win, tmp_path):
    here = _ours(tmp_path, tmp_path / "dl", "locked1", password=PASSWORD)
    other = _ours(tmp_path, tmp_path / "elsewhere", "locked2", password=PASSWORD)
    win.queue.pause()
    _send(win, "extract-here", here)
    _send(win, "extract", other)                             # "Extract…" on another protected archive
    assert here.name in win.banner.text()                    # nothing was asked about `other` yet
    win.extract_tab.start_button.click()                     # ... until the person presses Restore for it
    assert other.name in win.banner.text() and win.banner.has_secret_field()
    win.banner.submit_secret(PASSWORD)
    qtbot.waitUntil(lambda: win.banner.has_secret_field() and here.name in win.banner.text(), timeout=5000)
    win.banner.submit_secret(PASSWORD)
    qtbot.waitUntil(lambda: len(win.queue.jobs) == 2, timeout=5000)
    assert {(j.inputs[0], j.dest_mode) for j in win.queue.jobs} == {(other, ""), (here, "here")}


# -- 7. an entry that is called off says so -------------------------------------------------------------------

def test_an_empty_password_is_said_not_swallowed(qtbot, win, tmp_path):
    archive = _ours(tmp_path, tmp_path / "dl", password=PASSWORD)
    _send(win, "extract-here", archive)
    win.banner.submit_secret("")
    qtbot.wait(100)
    assert win.queue.jobs == []
    assert "No password" in win.banner.text() and archive.name in win.banner.text()


def test_an_empty_password_is_still_said_when_the_next_archive_is_asked_about(qtbot, win, tmp_path):
    first = _ours(tmp_path, tmp_path / "dl", "locked1", password=PASSWORD)
    second = _ours(tmp_path, tmp_path / "dl", "locked2", password=PASSWORD)
    win.queue.pause()
    _send(win, "test", first)
    _send(win, "test", second)
    win.banner.submit_secret("")
    qtbot.waitUntil(lambda: win.banner.has_secret_field() and second.name in win.banner.text(), timeout=5000)
    assert "No password" in win.banner.text() and first.name in win.banner.text()


def test_compress_dots_arriving_during_the_quiet_period_says_the_quick_start_was_called_off(qtbot, win, tmp_path):
    """"Compress to an .excmp here" on a.txt; a moment later "Compress…" on b.txt. Both ended on the
    Compress tab and nothing started, which is right, and nothing said so."""
    a, b = tmp_path / "one" / "a.txt", tmp_path / "two" / "b.txt"
    for item in (a, b):
        item.parent.mkdir()
        item.write_text("x" * 5000)
    win.quick_quiet_ms = 60_000
    win.queue.pause()
    _send(win, "compress-here", a)
    _send(win, "compress", b)
    assert win._pending == [a, b] and not win._quick_start
    assert "a.txt" in win.banner.text() and "not started" in win.banner.text()
    qtbot.waitUntil(lambda: win._analyses_out == 0, timeout=120_000)
    assert win.queue.jobs == []


def test_a_drop_during_the_quiet_period_says_it_too(qtbot, win, tmp_path):
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    for item in (a, b):
        item.write_text("x" * 5000)
    win.quick_quiet_ms = 60_000
    win.queue.pause()
    _send(win, "compress-here", a)
    win.add_paths([b])
    assert "not started" in win.banner.text()
    qtbot.waitUntil(lambda: win._analyses_out == 0, timeout=120_000)
    assert win.queue.jobs == []


def test_more_items_of_the_same_request_are_not_a_calling_off(qtbot, win, tmp_path):
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    for item in (a, b):
        item.write_text("x" * 5000)
    win.quick_quiet_ms = 60_000
    win.queue.pause()
    _send(win, "compress-here", a)
    _send(win, "compress-here", b)
    assert win._quick_start and "not started" not in win.banner.text()
    win.quick_quiet_ms = 0
    win._quick_timer.start(0)
    qtbot.waitUntil(lambda: len(win.queue.jobs) == 1, timeout=120_000)


# -- 2. Cancel while a finished restore is being put in place ----------------------------------------------

def test_cancel_during_the_placing_of_a_finished_restore_still_says_where_the_restore_is(qtbot, win, tmp_path, monkeypatch):
    """The bar is at 100% and the job seems stuck (the move is being tried again): the person presses
    Cancel. The job ended as "cancelled" and the complete restore in its private folder was never named."""
    monkeypatch.setattr(engine, "_RENAME_RETRY_DELAYS", (0.0,))
    archive = _ours(tmp_path, tmp_path / "dl", "kept", {"proj/a.txt": "x", "proj/b.txt": "y"})
    held, placing, go = [], threading.Event(), threading.Event()
    real = engine._put_in_place

    def put(stage, *a, **k):
        held.append(open(next(p for p in stage.content.rglob("*") if p.is_file()), "rb"))
        placing.set()
        go.wait(60)                                          # ... while the person reaches for Cancel
        return real(stage, *a, **k)
    monkeypatch.setattr(engine, "_put_in_place", put)
    _send(win, "extract-to-folder", archive)
    try:
        qtbot.waitUntil(placing.is_set, timeout=120_000)
        win.queue.cancel(win.queue.jobs[0].id)
        go.set()
        (job,) = _done(win, qtbot, 1)
    finally:
        go.set()
        for handle in held:
            handle.close()
    assert job.state is JobState.FAILED                      # not "cancelled": there is something to tell
    (stage,) = [p for p in archive.parent.iterdir() if p.name.startswith("~x-")]
    assert str(stage / "c") in job.error and "restored" in job.error
    assert sorted(p.name for p in (stage / "c" / "proj").iterdir()) == ["a.txt", "b.txt"]
    assert str(stage / "c") in win.results.subline.text()


# -- 6. a password-protected archive that is not ours is asked about too -------------------------------------

def _protected_foreign(tmp_path, name: str, extra=()) -> Path:
    seven = find_tools()["7z"].path
    src = tmp_path / "plain"
    src.mkdir(exist_ok=True)
    (src / "a.txt").write_text("secret " * 100)
    (src / "b.txt").write_text("more")
    archive = tmp_path / "dl" / name
    archive.parent.mkdir(exist_ok=True)
    made = subprocess.run([seven, "a", f"-p{PASSWORD}", *extra, str(archive), str(src / "a.txt"), str(src / "b.txt")],
                          capture_output=True)
    if made.returncode != 0:
        pytest.skip("this 7-Zip cannot write that kind of protected archive")
    return archive


@needs_7z
@pytest.mark.parametrize("name,extra", [("names-plain.zip", ()), ("names-hidden.7z", ("-mhe=on",))])
@pytest.mark.parametrize("action", ["extract-to-folder", "extract-here", "test"])
def test_a_protected_archive_that_is_not_ours_is_asked_for_its_password(qtbot, win, tmp_path, name, extra, action):
    """It failed with "cannot be opened without a password" and that was the end of it."""
    archive = _protected_foreign(tmp_path, name, extra)
    _send(win, action, archive)
    (first,) = _done(win, qtbot, 1)
    assert first.state is JobState.FAILED and "password" in first.error
    qtbot.waitUntil(lambda: win.banner.has_secret_field(), timeout=5000)
    assert archive.name in win.banner.text() and "password-protected" in win.banner.text()
    win.banner.submit_secret("not it")
    _done(win, qtbot, 2)
    qtbot.waitUntil(lambda: win.banner.has_secret_field(), timeout=5000)
    assert "did not open" in win.banner.text()
    win.banner.submit_secret(PASSWORD)
    job = _done(win, qtbot, 3)[-1]
    assert job.state is JobState.DONE, job.error
    if action == "test":
        assert job.kind is JobKind.VERIFY and job.result.tested == 2
    else:
        assert sorted(p.name for p in job.out_path.iterdir() if p.suffix == ".txt") == ["a.txt", "b.txt"]
    assert not [p for p in archive.parent.iterdir() if p.name.startswith("~x-")]
    assert all(PASSWORD not in line and "not it" not in line for j in win.queue.jobs for line in j.log)


# -- 10. "Compare with a folder…" compares the archive that was there when it was asked ---------------------

def test_compare_is_about_the_archive_that_was_shown_when_the_folder_was_asked_for(qtbot, win, tmp_path, monkeypatch):
    """The folder picker is open; meanwhile another archive arrives on the tab (an Explorer entry).
    The folder was then compared with the NEW archive, which nobody chose it for."""
    asked_for = _ours(tmp_path, tmp_path / "dl", "asked")
    arrived = _ours(tmp_path, tmp_path / "dl", "arrived")
    tab = win.extract_tab
    tab.set_archive(asked_for)
    started = []
    monkeypatch.setattr(tab, "start_compare", lambda folder, *a: started.append(Path(folder)) or True)

    def picker(*a, **k):
        tab.set_archive(arrived)                             # what happens while the picker is open
        return str(tmp_path)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(picker))
    tab._compare_clicked()
    assert started == []
    assert "changed" in tab.status.text() and "asked.excmp" in tab.status.text()


def test_compare_starts_when_the_archive_is_still_the_same(qtbot, win, tmp_path, monkeypatch):
    archive = _ours(tmp_path, tmp_path / "dl")
    tab = win.extract_tab
    tab.set_archive(archive)
    started = []
    monkeypatch.setattr(tab, "start_compare", lambda folder, *a: started.append(Path(folder)) or True)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(tmp_path)))
    tab._compare_clicked()
    assert started == [tmp_path]
