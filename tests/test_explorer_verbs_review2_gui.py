"""The second adversarial review of the Explorer submenu's window half: each test here failed before its fix.

* A password-protected archive sent by "Extract to a new folder" or "Extract here": one mistyped
  password (or closing the question) and then the Restore button in front of the person replaced
  their files. The entry had written the archive's own folder into the Restore tab's destination
  field, and the "never replace" mode was used up by the first attempt.
* A late result from an older analysis could supply the profile and the estimate of a quick job.
* A quick compression that was refused, or whose items had gone, said nothing.
* An archive that ended up in two places said nothing in the window.

Everything is under ``tmp_path``. No test here makes a Windows device-name file.
"""

from __future__ import annotations

import shutil
import time
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QDialog, QMessageBox                    # noqa: E402

import gui.queue_manager as QM                                        # noqa: E402
from excmp import engine                                              # noqa: E402
from excmp import intake as I                                         # noqa: E402
from excmp.planner import Profile                                     # noqa: E402
from excmp.stages.base import StageContext                            # noqa: E402
from excmp.tools import find_tools                                    # noqa: E402
from gui.mainwindow import MainWindow                                 # noqa: E402
from gui.models import JobKind, JobState                              # noqa: E402

needs_7z = pytest.mark.skipif(find_tools().get("7z") is None, reason="7-Zip is not installed here")
PASSWORD = "correct horse battery staple"
EDITED = "EDITED BY THE PERSON SINCE"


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


def _protected_with_an_edited_file_beside_it(tmp_path):
    dl = tmp_path / "dl"
    archive = _ours(tmp_path, dl, password=PASSWORD)
    mine = dl / "proj" / "a.txt"
    mine.parent.mkdir()
    mine.write_text(EDITED)
    return archive, mine


# -- 1. a protected archive: no retry, by any route, replaces the person's files ------------------------

@pytest.mark.parametrize("action,mode", [("extract-to-folder", "folder"), ("extract-here", "here")])
def test_the_entry_never_puts_the_archives_own_folder_in_the_restore_tabs_destination(qtbot, win, tmp_path, action, mode):
    """The cause. That field is what the Restore button uses, with no "never replace" rule of its own."""
    archive, _mine = _protected_with_an_edited_file_beside_it(tmp_path)
    _send(win, action, archive)
    assert win.banner.has_secret_field() and archive.name in win.banner.text()
    tab = win.extract_tab
    assert tab.archive_edit.text() == str(archive)
    assert Path(tab.dest_edit.text()) == archive.parent / "one"          # the tab's own, safe suggestion
    assert Path(tab.dest_edit.text()) != archive.parent


@pytest.mark.parametrize("action,mode", [("extract-to-folder", "folder"), ("extract-here", "here")])
def test_a_wrong_password_is_asked_for_again_and_the_job_keeps_its_mode(qtbot, win, tmp_path, action, mode):
    archive, mine = _protected_with_an_edited_file_beside_it(tmp_path)
    _send(win, action, archive)
    win.banner.submit_secret("not the password")
    (failed,) = _done(win, qtbot, 1)
    assert failed.state is JobState.FAILED and failed.dest_mode == mode
    qtbot.waitUntil(lambda: win.banner.has_secret_field(), timeout=5000)     # asked again, by itself
    assert archive.name in win.banner.text() and "did not open" in win.banner.text()
    win.banner.submit_secret(PASSWORD)
    _failed, job = _done(win, qtbot, 2)
    assert job.state is JobState.DONE, job.error
    assert job.dest_mode == mode and job.out_path == archive.parent / "one"  # a name was taken: a new folder
    assert mine.read_text() == EDITED
    assert (job.out_path / "proj" / "a.txt").read_text() == "hello"
    assert win.banner.secret_text() == ""


@pytest.mark.parametrize("first", ["wrong password", "question closed", "job cancelled"])
def test_the_restore_button_after_a_failed_attempt_does_not_replace_the_persons_file(qtbot, win, tmp_path, first):
    """The obvious next move: the Restore button that is in front of the person."""
    archive, mine = _protected_with_an_edited_file_beside_it(tmp_path)
    jobs = 0
    if first == "job cancelled":
        win.queue.pause()
    _send(win, "extract-to-folder", archive)
    assert win.banner.has_secret_field()
    if first == "wrong password":
        win.banner.submit_secret("not the password")
        jobs = 1
        _done(win, qtbot, jobs)
    elif first == "question closed":
        win.banner._on_dismiss()
        qtbot.wait(100)
    else:
        win.banner.submit_secret(PASSWORD)
        jobs = 1
        win.queue.cancel(win.queue.jobs[0].id)
        win.queue.resume()
        _done(win, qtbot, jobs)
    tab = win.extract_tab
    assert tab.archive_edit.text() == str(archive)
    assert Path(tab.dest_edit.text()) == archive.parent / "one"
    assert tab.request_extract()                             # the Restore button
    qtbot.waitUntil(lambda: win.banner.has_secret_field(), timeout=5000)
    win.banner.submit_secret(PASSWORD)
    job = _done(win, qtbot, jobs + 1)[-1]
    assert job.state is JobState.DONE, job.error
    assert job.out_path == archive.parent / "one"            # where the field said, in plain sight
    assert mine.read_text() == EDITED
    assert sorted(p.name for p in archive.parent.iterdir()) == ["one", "one.excmp", "proj"]


def test_a_protected_archive_is_asked_about_even_while_a_restore_is_running(qtbot, win, tmp_path):
    """The Restore tab's button is off while a restore runs. The entry went through that button, so
    the click did nothing at all: no question, no job, no word."""
    archive = _ours(tmp_path, tmp_path / "dl", password=PASSWORD)
    win.queue.pause()
    win.extract_tab.set_running(10.0, None)                  # what a running restore does to the tab
    _send(win, "extract-here", archive)
    assert win.banner.has_secret_field() and archive.name in win.banner.text()
    win.banner.submit_secret(PASSWORD)
    (job,) = win.queue.jobs
    assert (job.kind, job.dest_mode, job.password) == (JobKind.EXTRACT, "here", PASSWORD)


def test_a_wrong_password_for_a_test_is_asked_for_again_too(qtbot, win, tmp_path):
    archive = _ours(tmp_path, tmp_path / "dl", password=PASSWORD)
    _send(win, "test", archive)
    win.banner.submit_secret("nope")
    _done(win, qtbot, 1)
    qtbot.waitUntil(lambda: win.banner.has_secret_field(), timeout=5000)
    win.banner.submit_secret(PASSWORD)
    job = _done(win, qtbot, 2)[-1]
    assert job.kind is JobKind.VERIFY and job.state is JobState.DONE, job.error


def test_a_job_that_fails_for_another_reason_is_not_asked_about_again(qtbot, win, tmp_path):
    junk = tmp_path / "dl" / "junk.excmp"
    junk.parent.mkdir()
    junk.write_bytes(b"not an archive")
    _send(win, "extract-to-folder", junk)
    _done(win, qtbot, 1)
    qtbot.wait(200)
    assert not win.banner.has_secret_field()


# -- 3, in the window: an archive that ended up in two places is said -------------------------------------

@needs_7z
def test_an_item_left_beside_the_archive_is_said_in_the_result_and_in_the_log(qtbot, win, tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "_RENAME_RETRY_DELAYS", (0.0,))
    dl = tmp_path / "dl"
    dl.mkdir()
    archive = dl / "bundle.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for name in ("a.txt", "b.txt", "c.txt"):
            z.writestr(name, name)
    real = engine._rename_no_replace

    def flaky(src, dst):
        src, dst = Path(src), Path(dst)
        going_in = src.parent.name == "c" and dst.parent == dl
        coming_back = dst.parent.name == "c"
        if (going_in and dst.name == "b.txt") or coming_back:
            raise PermissionError(13, "in use")
        return real(src, dst)
    monkeypatch.setattr(engine, "_rename_no_replace", flaky)
    _send(win, "extract-here", archive)
    (job,) = _done(win, qtbot, 1)
    assert job.state is JobState.DONE, job.error
    assert job.out_path == dl / "bundle" and (dl / "a.txt").is_file()
    said = win.results.subline.text()
    assert "a.txt" in said and "could not be moved back" in said and str(dl) in said
    assert win.results.hero.property("tone") == "warn"       # not the green of an ordinary restore
    assert any("a.txt" in line and "could not be moved back" in line for line in job.log)


# -- 8. a late result from an older analysis is not this request's ---------------------------------------

def test_a_late_result_from_an_older_analysis_does_not_replace_the_newer_one(qtbot, win, tmp_path):
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_text("a" * 4000)
    b.write_text("b" * 9000)
    with qtbot.waitSignal(win.analysisFinished, timeout=120_000):
        win.add_paths([a])
    old_generation, old = win._analysis_gen, (list(win._infos), win._summary)
    with qtbot.waitSignal(win.analysisFinished, timeout=120_000):
        win.add_paths([b])
    both = win._summary.total_bytes
    assert both == 13000 and win._analysis_gen != old_generation
    win._on_analysis_result(old_generation, *old)            # the first worker reports late
    assert win._summary.total_bytes == both and len(win._infos) == 2


def test_a_quick_job_never_starts_on_an_older_analysis_that_arrived_last(qtbot, win, tmp_path, monkeypatch):
    """Two analyses are out (one item, then two). The NEWER reports first and the older one last. With
    only a count of analyses still out, the last to arrive started the job with its own summary."""
    a, b = tmp_path / "a.txt", tmp_path / "b.txt"
    a.write_text("a" * 4000)
    b.write_text("b" * 9000)
    held = []
    monkeypatch.setattr(win._analysis_pool, "start", lambda worker: held.append(worker))
    win.queue.pause()
    win.quick_quiet_ms = 0
    _send(win, "compress-here", a)
    _send(win, "compress-here", b)                           # same folder, same click: one request
    older, newer = held
    newer.run()                                              # the newer analysis is quicker
    older.run()
    qtbot.waitUntil(lambda: len(win.queue.jobs) == 1, timeout=30_000)
    (job,) = win.queue.jobs
    assert job.inputs == [a, b]
    assert job.summary is not None and job.summary.total_bytes == 13000


# -- 9. a quick compression that does not happen says why -------------------------------------------------

def test_a_refused_quick_compression_drops_its_item_so_the_next_request_is_not_mixed_into_it(qtbot, win, tmp_path):
    """The refused item stayed on the Compress tab. The next request, from another folder, was merged
    into it, and its "Added to the items…" line took the place of the warning."""
    refused = tmp_path / "one" / "whole-drive.txt"
    wanted = tmp_path / "two" / "notes.txt"
    for item in (refused, wanted):
        item.parent.mkdir()
        item.write_text("x" * 4000)
    win.queue.pause()
    win.quick_quiet_ms = 0
    real = win._quick_output_for
    win._quick_output_for = lambda inputs: None if inputs == [refused] else real(inputs)
    with qtbot.waitSignal(win.analysisFinished, timeout=120_000):
        _send(win, "compress-here", refused)
    qtbot.waitUntil(lambda: not win._quick_start, timeout=30_000)
    assert win._pending == [] and win.queue.jobs == []
    assert "Nothing was started" in win.banner.text() and "whole-drive.txt" in win.banner.text()
    _send(win, "compress-here", wanted)
    qtbot.waitUntil(lambda: len(win.queue.jobs) == 1, timeout=120_000)
    (job,) = win.queue.jobs
    assert job.inputs == [wanted] and job.out_path == wanted.parent / "notes.excmp"


def test_a_waiting_request_whose_items_are_gone_is_said_not_dropped_in_silence(qtbot, win, tmp_path, monkeypatch):
    real = QM.analyze_file

    def slow(file, root):
        time.sleep(0.8)
        return real(file, root)
    monkeypatch.setattr(QM, "analyze_file", slow)
    first = tmp_path / "one" / "Alpha"
    gone = tmp_path / "two" / "Beta"
    for folder in (first, gone):
        folder.mkdir(parents=True)
        (folder / "f.txt").write_text("x" * 2000)
    win.queue.pause()
    win.quick_quiet_ms = 100
    _send(win, "compress-here", first)
    _send(win, "compress-here", gone)                        # waits for its turn
    assert win._quick_waiting
    shutil.rmtree(gone)
    qtbot.waitUntil(lambda: len(win.queue.jobs) == 1 and not win._quick_waiting, timeout=120_000)
    qtbot.wait(300)
    assert [j.inputs for j in win.queue.jobs] == [[first]]
    assert "Beta" in win.banner.text() and "no longer there" in win.banner.text()
