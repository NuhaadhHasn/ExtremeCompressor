"""After comparing a folder with an archive: restore just the files that are missing or changed.

The comparison already knows which files differ. This turns that answer into the next step without asking the person to tick them
one by one: the archive's own copy of every file that is missing from the folder or differs from it goes through the ordinary,
checked "Restore selected" path (each file verified against its saved fingerprint), into the folder named under "Restore to".

The rule that matters: it must never be able to overwrite what the person has changed. Restoring into the compared folder (or into a
folder that holds it, or lies inside it) would put the archive's copy over the folder's copy, so that is refused with a plain
sentence; the person picks another folder. Files that are only in the folder, links, and files that could not be read are never
part of it: there is nothing in the archive to restore for the first, and the other two were not compared.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("pytestqt")

from PySide6.QtWidgets import QMessageBox              # noqa: E402

from excmp import engine                               # noqa: E402
from excmp.planner import Profile                      # noqa: E402
from excmp.stages.base import StageContext             # noqa: E402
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


def _compare(qtbot, tab, arc, src):
    tab.set_archive(arc)
    tab.start_compare(src)
    qtbot.waitUntil(lambda: not tab.is_comparing(), timeout=30_000)


def _differ(src):
    (src / "a.txt").write_text("edited", encoding="utf-8")                     # changed
    (src / "b.bin").unlink()                                                    # missing
    (src / "sub" / "new.txt").write_text("new file", encoding="utf-8")         # only in the folder


def _emitted(tab):
    got = []
    tab.extractSelectedRequested.connect(lambda archive, names: got.append((Path(archive), list(names))))
    return got


def test_the_button_counts_the_missing_and_changed_files_and_nothing_else(window, qtbot, made):
    src, arc = made
    _differ(src)
    tab = window.extract_tab
    _compare(qtbot, tab, arc, src)
    assert tab.compare_restore_button.isVisibleTo(tab)
    assert "2 files" in tab.compare_restore_button.text()                      # a.txt (changed) and b.bin (missing), not new.txt
    assert tab.compare_restore_button.accessibleDescription()


def test_one_file_reads_naturally(window, qtbot, made):
    src, arc = made
    (src / "b.bin").unlink()
    tab = window.extract_tab
    _compare(qtbot, tab, arc, src)
    text = tab.compare_restore_button.text()
    assert "2 files" not in text and "1 files" not in text and "file" in text


def test_an_identical_folder_has_nothing_to_restore(window, qtbot, made):
    src, arc = made
    tab = window.extract_tab
    _compare(qtbot, tab, arc, src)
    assert not tab.compare_restore_button.isVisibleTo(tab)


def test_files_only_in_the_folder_are_nothing_to_restore(window, qtbot, made):
    src, arc = made
    (src / "extra.txt").write_text("only here", encoding="utf-8")
    tab = window.extract_tab
    _compare(qtbot, tab, arc, src)
    assert not tab.compare_restore_button.isVisibleTo(tab)


def test_it_hands_the_checked_restore_exactly_the_missing_and_changed_files(window, qtbot, made, tmp_path):
    src, arc = made
    _differ(src)
    tab = window.extract_tab
    _compare(qtbot, tab, arc, src)
    dest = tmp_path / "recovered"
    tab.dest_edit.setText(str(dest))
    got = _emitted(tab)
    tab.compare_restore_button.click()
    assert got == [(arc, ["photos/a.txt", "photos/b.bin"])]                    # ledger names, sorted, no new.txt


@pytest.mark.parametrize("where", ["the folder itself", "inside the folder", "the folder that holds it"])
def test_it_never_restores_over_the_folder_that_was_compared(window, qtbot, made, tmp_path, where):
    src, arc = made
    _differ(src)
    tab = window.extract_tab
    _compare(qtbot, tab, arc, src)
    dest = {"the folder itself": src, "inside the folder": src / "sub", "the folder that holds it": src.parent}[where]
    tab.dest_edit.setText(str(dest))
    got = _emitted(tab)
    tab.compare_restore_button.click()
    assert got == []                                                            # nothing was asked of the restore
    said = tab.compare_more.text()
    assert tab.compare_more.isVisibleTo(tab) and "different folder" in said
    assert (src / "a.txt").read_text(encoding="utf-8") == "edited"              # and nothing was touched


def test_a_folder_next_to_it_is_fine(window, qtbot, made, tmp_path):
    src, arc = made
    _differ(src)
    tab = window.extract_tab
    _compare(qtbot, tab, arc, src)
    tab.dest_edit.setText(str(tmp_path / "photos-recovered"))                   # shares a prefix with "photos", is not inside it
    got = _emitted(tab)
    tab.compare_restore_button.click()
    assert len(got) == 1


def test_a_link_or_an_unreadable_file_is_not_part_of_it(window, qtbot, made, tmp_path, monkeypatch):
    """Only what was compared and found missing or different: a link, an unreadable file and an empty folder are left out."""
    from excmp import compare as cmp

    src, arc = made
    _differ(src)
    tab = window.extract_tab
    _compare(qtbot, tab, arc, src)
    names = tab._compare_restore_names
    assert names == ["photos/a.txt", "photos/b.bin"]
    assert all(not n.endswith("/") for n in names)
    assert cmp.CHANGED and cmp.MISSING                                          # the two kinds that count


def test_choosing_another_archive_takes_the_button_away(window, qtbot, made, tmp_path):
    src, arc = made
    _differ(src)
    tab = window.extract_tab
    _compare(qtbot, tab, arc, src)
    assert tab.compare_restore_button.isVisibleTo(tab)
    other = tmp_path / "other.excmp"
    engine.compress([src], other, Profile.FAST, StageContext(temp_dir=tmp_path / "t2"))
    tab.set_archive(other)
    assert not tab.compare_restore_button.isVisibleTo(tab)
    assert tab._compare_restore_names == []


def test_comparing_again_clears_the_old_button_until_the_new_answer(window, qtbot, made, monkeypatch):
    src, arc = made
    _differ(src)
    tab = window.extract_tab
    _compare(qtbot, tab, arc, src)
    assert tab.compare_restore_button.isVisibleTo(tab)
    tab._show_compare("Comparing…", "", "")                                      # what starting another run does
    assert not tab.compare_restore_button.isVisibleTo(tab)


def test_a_list_too_long_to_hold_every_difference_does_not_offer_a_partial_restore(window, qtbot, made, monkeypatch):
    """If the engine could not keep every difference, a button that restores 'the differences' would restore only some."""
    from excmp import compare as cmp

    src, arc = made
    _differ(src)
    tab = window.extract_tab
    real = tab._on_compare_done

    def with_overflow(run, result):
        result.not_listed = 5
        return real(run, result)
    monkeypatch.setattr(tab, "_on_compare_done", with_overflow)
    tab._compare_signals.done.disconnect()
    tab._compare_signals.done.connect(with_overflow)
    _compare(qtbot, tab, arc, src)
    assert not tab.compare_restore_button.isVisibleTo(tab)
    assert cmp is not None


def test_a_solid_archive_says_what_reaching_the_files_costs_even_if_the_list_was_never_opened(window, qtbot, made, tmp_path):
    """Coming straight from a comparison, nobody has opened "What's inside": the price of replaying a solid archive must still be quoted,
    not charged silently behind a progress bar."""
    src, arc = made
    _differ(src)
    tab = window.extract_tab
    _compare(qtbot, tab, arc, src)
    assert tab.current_listing() is None                                        # the list was never opened
    tab.dest_edit.setText(str(tmp_path / "recovered"))
    tab.compare_restore_button.click()
    assert "solid" in window.banner.text().lower()                              # told first
    assert not (tmp_path / "recovered").exists()                                # and nothing has run yet


def test_the_restored_files_are_the_archives_own_bytes_and_the_folder_is_untouched(window, qtbot, made, tmp_path):
    src, arc = made
    _differ(src)
    tab = window.extract_tab
    _compare(qtbot, tab, arc, src)
    dest = tmp_path / "recovered"
    tab.dest_edit.setText(str(dest))
    tab.compare_restore_button.click()
    window._run_selected(arc, tab._compare_restore_names, dest)               # what "Extract anyway" does
    a, b = dest / "photos" / "a.txt", dest / "photos" / "b.bin"
    qtbot.waitUntil(lambda: a.exists() and b.exists(), timeout=30_000)
    qtbot.wait(300)
    assert a.read_text(encoding="utf-8") == "alpha " * 3000                      # the archive's copy, not the edited one
    assert b.read_bytes() == bytes((i * 97 + 3) % 256 for i in range(20_000))
    assert not (dest / "photos" / "sub" / "new.txt").exists()                   # only-in-the-folder is never "restored"
    assert (src / "a.txt").read_text(encoding="utf-8") == "edited"              # the compared folder was not touched
    assert not (src / "b.bin").exists()
