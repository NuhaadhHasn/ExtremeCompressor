"""The Explorer submenu's entries, from the moment a launched process hands its work to the window.

Explorer starts ONE PROCESS PER SELECTED ITEM for a classic verb. The first becomes the window, the
rest hand over (``gui.singleinstance``), and ``MainWindow.handle_intake`` acts. What is pinned here:

* each entry does what its caption says, and the ones that ask nothing ("Extract here", "Extract to
  a new folder", "Test archive") become queue jobs at once, shown on the Activity tab;
* several archives selected together QUEUE (one job at a time, in arrival order) and never share or
  overwrite a destination;
* the result is said in the window, never in a modal dialog, and a foreign archive's test is never
  called a verification;
* "Compress to an .excmp here" starts by itself only when nothing else is waiting.

The registry is not touched here (see ``test_explorer_submenu.py`` for the menu's keys).
"""

from __future__ import annotations

import hashlib
import subprocess
import sys
import uuid
import zipfile
from pathlib import Path

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox          # noqa: E402

from excmp import engine                                                 # noqa: E402
from excmp import intake as I                                            # noqa: E402
from excmp.planner import Profile                                        # noqa: E402
from excmp.stages.base import StageContext                               # noqa: E402
from excmp.tools import find_tools                                       # noqa: E402
from gui.mainwindow import MainWindow                                    # noqa: E402
from gui.models import JobKind, JobState                                 # noqa: E402
from gui.singleinstance import IntakeBatcher, IntakeServer, acquire      # noqa: E402

needs_7z = pytest.mark.skipif(find_tools().get("7z") is None, reason="7-Zip is not installed here")
PASSWORD = "correct horse battery staple"
_REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def win(qtbot, monkeypatch):
    """A window that fails the test if anything modal is ever opened (the project's rule)."""
    popped = []
    monkeypatch.setattr(QMessageBox, "exec", lambda *a, **k: popped.append("QMessageBox.exec") or 0)
    for name in ("information", "warning", "critical", "question"):
        monkeypatch.setattr(QMessageBox, name, lambda *a, _n=name, **k: popped.append(_n) or 0)
    monkeypatch.setattr(QDialog, "exec", lambda *a, **k: popped.append("QDialog.exec") or 0)
    w = MainWindow()
    qtbot.addWidget(w)
    w.quick_quiet_ms = 0                                     # the quiet period has its own tests below
    w.toasts = []                                            # no real Windows notification from a test

    class _Quiet:
        def notify(self, title, body, path):
            w.toasts.append((title, body))
            return True
    w._notifier = _Quiet()
    yield w
    w.queue.shutdown()
    assert popped == [], f"a modal dialog was opened: {popped}"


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


def _zip(path: Path, entries: dict[str, str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in entries.items():
            z.writestr(name, text)
    return path


def _settle(win, qtbot, n=None):
    """Wait until every job in the queue has ended (``n``: and there are that many)."""
    qtbot.waitUntil(lambda: (n is None or len(win.queue.jobs) == n) and bool(win.queue.jobs)
                    and all(j.state.is_terminal for j in win.queue.jobs), timeout=180_000)
    return win.queue.jobs


def _send(win, action, *paths):
    win.handle_intake(I.Intake(action, tuple(Path(p) for p in paths)))


# -- the contract: every entry of the submenu is a verb the window knows --------------------

def test_every_entry_the_menu_installs_is_an_action_the_window_accepts():
    from excmp import shellmenu
    actions = {a for _, _, a in (*shellmenu._ARCHIVE_ITEMS, shellmenu._COMPARE_ITEM, *shellmenu._COMPRESS_ITEMS)}
    assert actions == {"extract-here", "extract-to-folder", "extract", "test", "open", "compare",
                       "compress", "compress-here"}
    assert actions <= set(I.ACTIONS)
    for action in actions:
        assert I.parse_intake([action, r"C:\x\a.zip"]).action == action


@pytest.mark.parametrize("action", ["extract-here", "extract-to-folder", "extract", "test", "open", "compare",
                                    "compress-here"])
def test_the_new_verbs_survive_the_hand_over_between_processes(action):
    """What a second process writes to the running window's pipe comes out as the same request."""
    original = I.Intake(action, (Path(r"C:\a b & c\Résumé 履歴書.zip"),))
    assert I.from_wire(I.to_wire(original, "abc123")) == original


def test_an_unknown_verb_is_never_an_action():
    assert I.from_wire(b'{"v":1,"action":"extract-over","paths":["C:\\\\a.zip"]}') is None
    assert I.from_wire(b'{"v":1,"action":"delete","paths":["C:\\\\a.zip"]}') is None
    # On the command line an unknown first word is read as a path to compress, never as a verb to obey.
    assert I.parse_intake(["delete", r"C:\a.zip"]).action == "compress"


# -- the entries that ask nothing start at once, as queue jobs -------------------------------------

@pytest.mark.parametrize("action,mode", [("extract-here", "here"), ("extract-to-folder", "folder")])
def test_the_extract_entries_queue_a_job_and_show_the_activity_tab(qtbot, win, tmp_path, action, mode):
    archive = _zip(tmp_path / "dl" / "bundle.zip", {"a.txt": "x"})
    win.queue.pause()                                        # queued, not run: this test is about the request
    before = win.extract_tab.archive_edit.text()
    _send(win, action, archive)
    (job,) = win.queue.jobs
    assert job.kind is JobKind.EXTRACT and job.dest_mode == mode
    assert job.inputs == [archive] and job.out_path == archive.parent
    assert win.tabs.currentWidget() is win.activity_page
    assert win.queue_table.topLevelItemCount() == 1          # a row with its own progress bar
    assert win.extract_tab.archive_edit.text() == before     # the Restore tab was not taken over
    assert not (archive.parent / "bundle").exists()          # nothing is made before the job runs


@pytest.mark.parametrize("action", ["test", "verify"])
def test_the_test_entry_queues_a_check_that_writes_nothing(qtbot, win, tmp_path, action):
    """``verify`` is what a menu installed before the submenu still sends."""
    archive = _zip(tmp_path / "dl" / "bundle.zip", {"a.txt": "x"})
    win.queue.pause()
    _send(win, action, archive)
    (job,) = win.queue.jobs
    assert job.kind is JobKind.VERIFY and job.inputs == [archive]
    assert win.tabs.currentWidget() is win.activity_page


def test_a_folder_is_not_an_archive_whatever_the_entry(qtbot, win, tmp_path):
    folder = tmp_path / "f.zip"
    folder.mkdir()
    for action in ("extract-here", "extract-to-folder", "test", "open", "compare", "extract"):
        _send(win, action, folder)
        assert "folder, not an archive" in win.banner.text()
    assert win.queue.jobs == []


def test_an_archive_that_is_gone_is_said_not_swallowed(qtbot, win, tmp_path):
    _send(win, "extract-to-folder", tmp_path / "gone.zip")
    assert "gone.zip" in win.banner.text() and win.queue.jobs == []


# -- real jobs: the result is said in the window, and several archives queue ------------------------

def test_extract_to_a_new_folder_runs_and_the_window_says_what_happened(qtbot, win, tmp_path):
    archive = _ours(tmp_path, tmp_path / "dl")
    _send(win, "extract-to-folder", archive)
    (job,) = _settle(win, qtbot, 1)
    assert job.state is JobState.DONE, job.error
    assert job.out_path == archive.parent / "one"            # the place chosen when the job ran
    assert (job.out_path / "proj" / "a.txt").read_text() == "hello"
    assert win.results.hero.text() == "Restored 1 file"
    assert "SHA-256" in win.results.subline.text() and "byte-identical" in win.results.subline.text()
    assert "Done" in win.queue_table.topLevelItem(0).text(3)


def test_extract_here_never_overwrites_a_file_that_is_already_there(qtbot, win, tmp_path):
    """The I5 review's finding, end to end: an edited a.txt beside the archive stays as edited."""
    archive = _ours(tmp_path, tmp_path / "dl")
    mine = archive.parent / "proj" / "a.txt"
    mine.parent.mkdir()
    mine.write_text("USER EDIT")
    _send(win, "extract-here", archive)
    (job,) = _settle(win, qtbot, 1)
    assert job.state is JobState.DONE, job.error
    assert mine.read_text() == "USER EDIT"
    assert job.out_path == archive.parent / "one"
    assert (job.out_path / "proj" / "a.txt").read_text() == "hello"


def test_several_selected_archives_queue_and_never_share_a_destination(qtbot, win, tmp_path):
    """Three processes, three hand-overs, arriving together. Each archive holds ``proj/a.txt`` with its
    own text; a race would leave one text three times, or two archives in one folder."""
    dl = tmp_path / "dl"
    archives = [_ours(tmp_path, dl, name=n, tree={"proj/a.txt": f"from {n}"}) for n in ("one", "two", "three")]
    started = []
    win.queue.jobStarted.connect(started.append)
    for archive in archives:
        _send(win, "extract-here", archive)
    assert [j.state for j in win.queue.jobs].count(JobState.QUEUED) >= 2     # they wait their turn
    jobs = _settle(win, qtbot, 3)
    assert [j.state for j in jobs] == [JobState.DONE] * 3, [j.error for j in jobs]
    assert started == [j.id for j in jobs]                                   # in the order they arrived
    assert [j.out_path for j in jobs] == [dl, dl / "two", dl / "three"]      # first one here, the rest beside
    texts = sorted((j.out_path / "proj" / "a.txt").read_text() for j in jobs)
    assert texts == ["from one", "from three", "from two"]


@needs_7z
def test_two_archives_of_the_same_name_get_two_folders(qtbot, win, tmp_path):
    dl = tmp_path / "dl"
    ours = _ours(tmp_path, dl, name="a")
    other = _zip(dl / "a.zip", {"readme.txt": "from the zip"})
    _send(win, "extract-to-folder", other)
    _send(win, "extract-to-folder", ours)
    jobs = _settle(win, qtbot, 2)
    assert [j.state for j in jobs] == [JobState.DONE] * 2, [j.error for j in jobs]
    assert [j.out_path for j in jobs] == [dl / "a", dl / "a (2)"]
    assert (dl / "a" / "readme.txt").read_text() == "from the zip"
    assert (dl / "a (2)" / "proj" / "a.txt").read_text() == "hello"


@needs_7z
def test_a_foreign_archive_is_restored_and_said_to_be_unchecked(qtbot, win, tmp_path):
    archive = _zip(tmp_path / "dl" / "bundle.zip", {"a.txt": "one", "sub/b.txt": "two"})
    _send(win, "extract-to-folder", archive)
    (job,) = _settle(win, qtbot, 1)
    assert job.state is JobState.DONE, job.error
    assert win.results.hero.text() == "Restored 2 files"
    assert "no SHA-256 ledger" in win.results.subline.text()
    assert "byte-identical" not in win.results.subline.text()


@needs_7z
def test_a_foreign_archive_restored_from_the_restore_tab_is_said_to_be_unchecked_there(qtbot, win, tmp_path):
    """The tab's own line, for a restore started from the tab (an Explorer entry's job is not its business)."""
    archive = _zip(tmp_path / "dl" / "bundle.zip", {"a.txt": "one", "sub/b.txt": "two"})
    tab = win.extract_tab
    tab.set_archive(archive)
    tab.dest_edit.setText(str(tmp_path / "out"))
    tab.start_button.click()
    (job,) = _settle(win, qtbot, 1)
    assert job.state is JobState.DONE, job.error
    assert "nothing could be checked" in tab.status.text()
    assert "verified" not in tab.status.text()


def test_testing_our_archive_is_the_checked_verify_and_says_so(qtbot, win, tmp_path):
    archive = _ours(tmp_path, tmp_path / "dl")
    before = sorted(p.name for p in archive.parent.iterdir())
    _send(win, "test", archive)
    (job,) = _settle(win, qtbot, 1)
    assert job.state is JobState.DONE, job.error
    assert win.results.hero.text() == "Verified 1 file"
    assert "SHA-256" in win.results.subline.text() and "nothing was written" in win.results.subline.text()
    # The desktop notification used to announce every check as "Compression finished ... saved 0 B (0%)".
    assert win.toasts == [("Archive check finished", "one.excmp: no problem found")]
    assert sorted(p.name for p in archive.parent.iterdir()) == before


@needs_7z
def test_testing_a_foreign_archive_is_7zips_test_and_is_never_called_verified(qtbot, win, tmp_path):
    archive = _zip(tmp_path / "dl" / "bundle.zip", {"a.txt": "one", "sub/b.txt": "two"})
    _send(win, "test", archive)
    (job,) = _settle(win, qtbot, 1)
    assert job.state is JobState.DONE, job.error
    said = win.results.hero.text() + " " + win.results.subline.text()
    assert win.results.hero.text() == "7-Zip’s test found no error in 2 files"
    assert "no SHA-256 ledger" in said and "nothing was written" in said
    assert "verified" not in said.lower() and "byte-identical" not in said
    assert any("no SHA-256 ledger" in line for line in job.log)
    assert win.toasts == [("Archive check finished", "bundle.zip: 7-Zip’s test found no error")]
    assert [p.name for p in archive.parent.iterdir()] == ["bundle.zip"]


@needs_7z
def test_a_single_compressed_stream_is_not_said_to_hold_zero_files(qtbot, win, tmp_path):
    """Measured on 7-Zip 26.02: a .bz2, .xz, .lzma or .zst lists no file, so the count is 0. The window
    said "no error in 0 files", which reads as "nothing was looked at"."""
    import bz2
    archive = tmp_path / "dl" / "notes.bz2"
    archive.parent.mkdir()
    archive.write_bytes(bz2.compress(b"a line of text. " * 500))
    _send(win, "test", archive)
    (job,) = _settle(win, qtbot, 1)
    assert job.state is JobState.DONE, job.error
    assert win.results.hero.text() == "7-Zip’s test found no error"
    assert "0 file" not in " ".join(job.log)


@needs_7z
def test_a_damaged_foreign_archive_fails_its_test_in_the_window(qtbot, win, tmp_path):
    import os
    archive = tmp_path / "dl" / "bundle.zip"
    archive.parent.mkdir()
    payload = os.urandom(4096)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as z:
        z.writestr("data.bin", payload)
    data = bytearray(archive.read_bytes())
    data[bytes(data).index(payload[:64]) + 1000] ^= 0xFF
    archive.write_bytes(bytes(data))
    _send(win, "test", archive)
    (job,) = _settle(win, qtbot, 1)
    assert job.state is JobState.FAILED
    assert win.results.hero.text() == "That job failed"
    assert "did not pass" in win.results.subline.text()


def test_a_file_that_is_not_an_archive_fails_as_a_job_and_leaves_nothing(qtbot, win, tmp_path):
    junk = tmp_path / "dl" / "junk.excmp"
    junk.parent.mkdir()
    junk.write_bytes(b"not an archive")
    _send(win, "extract-here", junk)
    _send(win, "extract-to-folder", junk)
    jobs = _settle(win, qtbot, 2)
    assert [j.state for j in jobs] == [JobState.FAILED] * 2
    assert [p.name for p in junk.parent.iterdir()] == ["junk.excmp"]
    assert win.results.hero.text() == "That job failed"


# -- the entries that ask something open the Restore tab ----------------------------------------------

def test_extract_with_dots_opens_the_restore_tab_and_starts_nothing(qtbot, win, tmp_path):
    archive = _zip(tmp_path / "dl" / "bundle.zip", {"a.txt": "x"})
    _send(win, "extract", archive)
    assert win.tabs.currentWidget() is win.extract_tab
    assert win.extract_tab.archive_edit.text() == str(archive)
    assert win.extract_tab.dest_edit.text() == str(archive.parent / "bundle")
    assert win.queue.jobs == []


def test_open_as_archive_shows_what_is_inside(qtbot, win, tmp_path):
    archive = _ours(tmp_path, tmp_path / "dl")
    _send(win, "open", archive)
    tab = win.extract_tab
    assert win.tabs.currentWidget() is tab and tab.archive_edit.text() == str(archive)
    assert tab.contents_toggle.isChecked()
    assert tab.contents.topLevelItemCount() == 1
    assert win.queue.jobs == []


@needs_7z
def test_open_as_archive_lists_a_foreign_archive_too(qtbot, win, tmp_path):
    archive = _zip(tmp_path / "dl" / "bundle.zip", {"a.txt": "one", "b.txt": "two"})
    _send(win, "open", archive)
    tab = win.extract_tab
    assert tab.contents_toggle.isChecked()
    qtbot.waitUntil(lambda: tab.contents.topLevelItemCount() == 2, timeout=60_000)


def test_open_as_archive_on_a_protected_archive_says_why_it_cannot_list(qtbot, win, tmp_path):
    archive = _ours(tmp_path, tmp_path / "dl", password=PASSWORD)
    _send(win, "open", archive)
    assert win.extract_tab.archive_edit.text() == str(archive)
    assert not win.extract_tab.contents_toggle.isChecked()
    assert "password-protected" in win.banner.text()


def test_compare_asks_for_the_folder_and_starts_the_comparison(qtbot, win, tmp_path, monkeypatch):
    archive = _ours(tmp_path, tmp_path / "dl")
    folder = tmp_path / "src-one"
    asked, started = [], []
    monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                        staticmethod(lambda *a, **k: asked.append(a[1]) or str(folder)))
    monkeypatch.setattr(win.extract_tab, "start_compare", lambda f, *a: started.append(Path(f)) or True)
    _send(win, "compare", archive)
    assert asked == []                                       # the picker opens after the hand-over returns
    qtbot.waitUntil(lambda: started == [folder], timeout=5000)
    assert len(asked) == 1 and win.tabs.currentWidget() is win.extract_tab
    assert win.extract_tab.archive_edit.text() == str(archive)
    assert win.queue.jobs == []


def test_compare_with_no_folder_chosen_does_nothing(qtbot, win, tmp_path, monkeypatch):
    archive = _ours(tmp_path, tmp_path / "dl")
    asked = []
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: asked.append(1) or ""))
    _send(win, "compare", archive)
    qtbot.waitUntil(lambda: asked == [1], timeout=5000)
    assert not win.extract_tab.is_comparing()


def test_compare_on_a_foreign_archive_says_why_not_and_asks_nothing(qtbot, win, tmp_path, monkeypatch):
    archive = _zip(tmp_path / "dl" / "bundle.zip", {"a.txt": "x"})
    monkeypatch.setattr(QFileDialog, "getExistingDirectory",
                        staticmethod(lambda *a, **k: pytest.fail("a folder was asked for")))
    _send(win, "compare", archive)
    qtbot.wait(50)
    assert "cannot be compared" in win.banner.text() and "fingerprints" in win.banner.text()


# -- password-protected archives: one question at a time ----------------------------------------------

def test_a_protected_archive_is_asked_for_its_password_then_extracted_to_a_new_folder(qtbot, win, tmp_path):
    archive = _ours(tmp_path, tmp_path / "dl", password=PASSWORD)
    _send(win, "extract-to-folder", archive)
    assert win.queue.jobs == []                              # nothing can start without the password
    assert win.banner.has_secret_field() and archive.name in win.banner.text()
    win.banner.submit_secret(PASSWORD)
    (job,) = _settle(win, qtbot, 1)
    assert job.state is JobState.DONE, job.error
    assert job.dest_mode == "folder" and job.out_path == archive.parent / "one"
    assert (job.out_path / "proj" / "a.txt").read_text() == "hello"
    assert win.banner.secret_text() == ""


def test_several_protected_archives_are_asked_one_after_the_other(qtbot, win, tmp_path):
    first = _ours(tmp_path, tmp_path / "dl", name="first", password=PASSWORD)
    second = _ours(tmp_path, tmp_path / "dl", name="second", password=PASSWORD)
    third = _ours(tmp_path, tmp_path / "dl", name="third", password=PASSWORD)
    win.queue.pause()
    for archive in (first, second, third):
        _send(win, "test", archive)
    assert first.name in win.banner.text() and win.queue.jobs == []
    win.banner.submit_secret(PASSWORD)
    qtbot.waitUntil(lambda: win.banner.has_secret_field() and second.name in win.banner.text(), timeout=5000)
    assert [j.inputs[0] for j in win.queue.jobs] == [first]
    assert win.queue.jobs[0].password == PASSWORD
    win.banner._on_dismiss()                                 # the person closes the second question
    qtbot.waitUntil(lambda: win.banner.has_secret_field() and third.name in win.banner.text(), timeout=5000)
    win.banner.submit_secret(PASSWORD)
    qtbot.waitUntil(lambda: len(win.queue.jobs) == 2, timeout=5000)
    assert [j.inputs[0] for j in win.queue.jobs] == [first, third]


def test_a_mode_meant_for_one_archive_is_not_applied_to_another(qtbot, win, tmp_path):
    """The question was closed; a later ordinary restore of something else is an ordinary restore."""
    locked = _ours(tmp_path, tmp_path / "dl", name="locked", password=PASSWORD)
    plain = _ours(tmp_path, tmp_path / "dl", name="plain")
    win.queue.pause()
    _send(win, "extract-to-folder", locked)
    win.banner._on_dismiss()
    tab = win.extract_tab
    tab.set_archive(plain)
    tab.dest_edit.setText(str(plain.parent))
    tab.start_button.click()
    (job,) = win.queue.jobs
    assert job.inputs == [plain] and job.dest_mode == ""


# -- "Compress to an .excmp here" -------------------------------------------------------------------

def _quick(win, qtbot, *paths):
    """Send "Compress to an .excmp here" and wait until the window has decided: the analysis is in,
    the quiet period is over, and the request was either started or (items were waiting) declined."""
    with qtbot.waitSignal(win.analysisFinished, timeout=120_000):
        _send(win, "compress-here", *paths)
    qtbot.waitUntil(lambda: not win._quick_start or not win._pending, timeout=120_000)


def test_the_quick_compress_starts_by_itself_with_the_suggested_profile(qtbot, win, tmp_path):
    folder = tmp_path / "My Photos & Docs"
    folder.mkdir()
    (folder / "a.txt").write_text("hello " * 500)
    win.queue.pause()
    _quick(win, qtbot, folder)
    (job,) = win.queue.jobs
    assert job.kind is JobKind.COMPRESS and job.inputs == [folder]
    assert job.out_path == tmp_path / "My Photos & Docs.excmp"
    assert job.profile == win.presets.current_profile()
    assert job.summary is not None                           # the bar has an estimate to run against
    assert job.password is None and job.split is None and job.archive_format == "excmp"
    assert win._pending == [] and win.tabs.currentWidget() is win.activity_page


def test_the_quick_compress_ignores_a_one_off_setting_left_in_advanced(qtbot, win, tmp_path):
    """The caption promises an .excmp; a format or folder chosen for some other job must not leak in."""
    item = tmp_path / "notes.txt"
    item.write_text("hello " * 500)
    win.advanced_panel.output_dir.setText(str(tmp_path / "elsewhere"))
    box = win.advanced_panel.format_box
    box.setCurrentIndex(max(0, box.count() - 1))
    win.queue.pause()
    _quick(win, qtbot, item)
    (job,) = win.queue.jobs
    assert job.out_path == tmp_path / "notes.excmp" and job.archive_format == "excmp"


def test_the_quick_compress_never_takes_a_name_that_is_in_use(qtbot, win, tmp_path):
    folder = tmp_path / "v1.2 release"
    folder.mkdir()
    (folder / "a.txt").write_text("hello " * 500)
    (tmp_path / "v1.2 release.excmp").write_bytes(b"last week's archive")
    win.queue.pause()
    _quick(win, qtbot, folder)
    _quick(win, qtbot, folder)                               # again, while the first is still queued
    assert [j.out_path.name for j in win.queue.jobs] == ["v1.2 release (2).excmp", "v1.2 release (3).excmp"]
    assert (tmp_path / "v1.2 release.excmp").read_bytes() == b"last week's archive"


def test_several_items_become_one_archive_named_after_the_first(qtbot, win, tmp_path):
    a, b = tmp_path / "alpha.txt", tmp_path / "beta.txt"
    a.write_text("a" * 3000)
    b.write_text("b" * 3000)
    win.queue.pause()
    _quick(win, qtbot, a, b)
    (job,) = win.queue.jobs
    assert job.inputs == [a, b] and job.out_path == tmp_path / "alpha.excmp"


def test_the_quick_compress_does_not_start_what_somebody_is_still_choosing(qtbot, win, tmp_path):
    """Items are already waiting on the Compress tab: the new ones join them and nothing starts."""
    waiting, extra = tmp_path / "waiting.txt", tmp_path / "extra.txt"
    waiting.write_text("w" * 3000)
    extra.write_text("e" * 3000)
    with qtbot.waitSignal(win.analysisFinished, timeout=120_000):
        win.add_paths([waiting])
    _quick(win, qtbot, extra)
    assert win.queue.jobs == []
    assert win._pending == [waiting, extra]
    assert "Nothing was started" in win.banner.text()
    assert win.tabs.currentWidget() is win._scroll


def test_adding_something_by_hand_calls_the_quick_start_off(qtbot, win, tmp_path):
    first, dropped = tmp_path / "first.txt", tmp_path / "dropped.txt"
    first.write_text("f" * 3000)
    dropped.write_text("d" * 3000)
    win.quick_quiet_ms = 200
    _send(win, "compress-here", first)
    assert win._quick_start
    with qtbot.waitSignal(win.analysisFinished, timeout=120_000):
        win.add_paths([dropped])                             # a drop while it was still analysing
    qtbot.waitUntil(lambda: win._analyses_out == 0, timeout=120_000)
    qtbot.wait(400)                                          # past the quiet period
    assert win.queue.jobs == [] and not win._quick_start
    assert win._pending == [first, dropped]


def test_items_that_arrive_a_moment_apart_still_become_one_archive(qtbot, win, tmp_path):
    """Explorer's processes do not hand over in the same instant, and a first small file is analysed
    long before the last one arrives. Starting on "analysis done" made two archives out of one click."""
    a, b, c = (tmp_path / n for n in ("alpha.txt", "beta.txt", "gamma.txt"))
    for item in (a, b, c):
        item.write_text(item.name * 800)
    # No clock decides this test: the quiet period is a minute while the items arrive (no stalled
    # event loop outlasts it), and it is ended by hand once they are all in.
    win.quick_quiet_ms = 60_000
    win.queue.pause()
    with qtbot.waitSignal(win.analysisFinished, timeout=120_000):
        _send(win, "compress-here", a)                       # analysed at once: nothing must start yet
    assert win.queue.jobs == [] and win._pending == [a]
    _send(win, "compress-here", b)
    qtbot.wait(300)
    _send(win, "compress-here", c)
    assert win.queue.jobs == [] and win._quick_timer.isActive()
    win.quick_quiet_ms = 0
    win._quick_timer.start(0)                                # the quiet period ends now
    qtbot.waitUntil(lambda: len(win.queue.jobs) == 1 and win._analyses_out == 0, timeout=120_000)
    qtbot.wait(300)                                          # ... and no second archive follows
    (job,) = win.queue.jobs
    assert job.inputs == [a, b, c] and job.out_path == tmp_path / "alpha.excmp"
    assert job.summary is not None and job.summary.total_bytes == sum(p.stat().st_size for p in (a, b, c))


def test_the_quick_compress_end_to_end_makes_a_verified_archive_and_leaves_the_input_alone(qtbot, win, tmp_path):
    item = tmp_path / "report.txt"
    item.write_text("the same line again and again\n" * 400)
    digest = hashlib.sha256(item.read_bytes()).hexdigest()
    stamp = item.stat().st_mtime_ns
    _quick(win, qtbot, item)
    (job,) = _settle(win, qtbot, 1)
    assert job.state is JobState.DONE, job.error
    archive = tmp_path / "report.excmp"
    assert job.out_path == archive and archive.is_file()
    assert engine.test_any(archive, StageContext(temp_dir=tmp_path / "t")).verified == 1
    assert hashlib.sha256(item.read_bytes()).hexdigest() == digest and item.stat().st_mtime_ns == stamp
    assert sorted(p.name for p in tmp_path.glob("report*")) == ["report.excmp", "report.txt"]    # no .tmp left


# -- the batcher: compress entries join, archive entries each go at once -----------------------------

def test_quick_compress_hand_overs_join_into_one_request(qtbot):
    calls = []
    b = IntakeBatcher(calls.append, window_ms=120)
    for i in range(4):
        b.push(I.Intake("compress-here", (Path(rf"C:\f{i}.txt"),)))
    assert calls == []
    qtbot.waitUntil(lambda: len(calls) == 1, timeout=2000)
    assert calls[0].action == "compress-here"
    assert [p.name for p in calls[0].paths] == [f"f{i}.txt" for i in range(4)]


def test_the_two_compress_entries_are_never_mixed_into_one(qtbot):
    calls = []
    b = IntakeBatcher(calls.append, window_ms=120)
    b.push(I.Intake("compress", (Path(r"C:\a.txt"),)))
    b.push(I.Intake("compress-here", (Path(r"C:\b.txt"),)))
    qtbot.waitUntil(lambda: len(calls) == 2, timeout=2000)
    assert {(c.action, c.paths[0].name) for c in calls} == {("compress", "a.txt"), ("compress-here", "b.txt")}


@pytest.mark.parametrize("action", ["extract-here", "extract-to-folder", "test", "open", "compare", "extract"])
def test_every_archive_hand_over_is_passed_on_at_once_and_in_order(qtbot, action):
    calls = []
    b = IntakeBatcher(calls.append, window_ms=10_000)
    for i in range(5):
        b.push(I.Intake(action, (Path(rf"C:\a{i}.zip"),)))
    assert [(c.action, c.paths[0].name) for c in calls] == [(action, f"a{i}.zip") for i in range(5)]


# -- real processes: one per selected archive, as Explorer starts them -------------------------------

_CHILD = r'''
import sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
from PySide6.QtCore import QCoreApplication
from excmp.intake import parse_intake
from gui.singleinstance import IntakeServer, acquire
app = QCoreApplication([])
name = sys.argv[2]
intake = parse_intake(sys.argv[3:])                 # exactly what the verb's command line gives the program
sys.exit(0 if not acquire(IntakeServer(name), intake) else 10)      # 0: handed over; 10: became a window
'''


@pytest.fixture
def children():
    procs = []

    def start(name, *argv):
        proc = subprocess.Popen([sys.executable, "-I", "-c", _CHILD, str(_REPO), name, *argv],
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        procs.append(proc)
        return proc
    yield start
    for proc in procs:
        if proc.poll() is None:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            proc.wait(10)
        except Exception:                                    # noqa: BLE001
            pass


@pytest.mark.skipif(sys.platform != "win32", reason="the single-instance lock is a Windows mutex")
def test_one_process_per_selected_archive_all_reach_the_one_window_and_queue(qtbot, win, tmp_path, children):
    """Four archives selected, "Extract to a new folder" clicked: Explorer runs the command four times.
    Every process hands over and exits, and the window ends with four jobs, one per archive."""
    name = f"ExtremeCompressorTest-{uuid.uuid4().hex}"
    server = IntakeServer(name)
    assert acquire(server, None) is True                     # this test process is "the running window"
    batcher = IntakeBatcher(win.handle_intake, parent=win)
    server.received.connect(batcher.push)
    win.queue.pause()
    archives = [_zip(tmp_path / "dl" / f"sel & ect {i} é.zip", {"a.txt": str(i)}) for i in range(4)]
    try:
        procs = [children(name, "extract-to-folder", str(a)) for a in archives]
        qtbot.waitUntil(lambda: all(p.poll() is not None for p in procs), timeout=120_000)
        assert [p.returncode for p in procs] == [0, 0, 0, 0]             # none opened a window of its own
        qtbot.waitUntil(lambda: len(win.queue.jobs) == 4, timeout=30_000)
    finally:
        server.close()
    assert sorted(j.inputs[0] for j in win.queue.jobs) == sorted(archives)
    assert all(j.kind is JobKind.EXTRACT and j.dest_mode == "folder" for j in win.queue.jobs)
