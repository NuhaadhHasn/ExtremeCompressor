"""The third adversarial review of the Explorer submenu's engine: each test here failed before its fix.

The private folder's life had three holes, each one a broken promise of the user guide:

* a finished restore that was KEPT (it could not be put in place) was deleted a day later, when the
  program that blocked the move had also been holding the marker file, so the marker could not be
  taken away and the sweep took the folder for one a crash had left;
* a restore that failed, or a sweep, met a file in use: the marker went with everything else that
  could be deleted, and what was left looked like a kept restore for ever;
* an archive could BRING a folder shaped like a private folder, marker and all, and the next extract
  beside it swept it.

Also here: the size guard on a second restore over the same files, and device names written with
superscript digits. Nothing here makes a Windows device-name file. No Qt.
"""

from __future__ import annotations

import os
import re
import sys
import time
import zipfile
from pathlib import Path

import pytest

from excmp import engine
from excmp.manifest import ContainerError
from excmp.planner import Profile
from excmp.stages.base import StageContext
from excmp.tools import find_tools

needs_7z = pytest.mark.skipif(find_tools().get("7z") is None, reason="7-Zip is not installed here")
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows sharing rules")
STAGE = re.compile(r"^~x-[0-9a-f]{6}$")
DAY = 86400


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    monkeypatch.setattr(engine, "_RENAME_RETRY_DELAYS", (0.0, 0.0))


def _ctx(tmp_path) -> StageContext:
    return StageContext(temp_dir=tmp_path / "tmp")


def _ours(tmp_path, where: Path, name="one", tree=None) -> Path:
    src = tmp_path / f"src-{name}"
    for rel, text in (tree or {"proj/a.txt": "hello"}).items():
        target = src / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    where.mkdir(parents=True, exist_ok=True)
    archive = where / f"{name}.excmp"
    engine.compress(sorted(src.iterdir()), archive, Profile("fast"), _ctx(tmp_path))
    return archive


def _zip(path: Path, entries: dict[str, str], date=(2020, 1, 1, 0, 0, 0)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in entries.items():
            z.writestr(zipfile.ZipInfo(name, date_time=date), text)
    return path


def _names(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))


def _age(path: Path, seconds: float) -> None:
    then = time.time() - seconds
    for p in [path, *path.rglob("*")]:
        try:
            os.utime(p, (then, then))
        except OSError:
            pass


def _stages(folder: Path) -> list[Path]:
    return [p for p in folder.iterdir() if STAGE.match(p.name)]


# -- 1. a kept restore is kept: no sweep, on any later day, ever deletes it --------------------------------

@windows_only
def test_a_kept_restore_survives_the_sweep_even_when_its_marker_could_not_be_taken_away(tmp_path, monkeypatch):
    """The program that blocked the move was reading every new file in the folder, the marker too. The
    error said "they are complete in ~x-…\\c"; two days later an unrelated extract deleted them."""
    dl = tmp_path / "dl"
    archive = _ours(tmp_path, dl, "keepme", {"proj/a.txt": "precious", "proj/b.txt": "more"})
    held, real = [], engine._put_in_place

    def with_another_program_reading(stage, *a, **k):
        held.append(open(stage.root / engine._STAGE_MARKER, "r"))
        held.append(open(next(p for p in stage.content.rglob("*") if p.is_file()), "rb"))
        return real(stage, *a, **k)
    monkeypatch.setattr(engine, "_put_in_place", with_another_program_reading)
    try:
        with pytest.raises(engine.RestoreNotPlacedError):
            engine.extract_beside(archive, "folder", _ctx(tmp_path))
    finally:
        for handle in held:
            handle.close()
    monkeypatch.setattr(engine, "_put_in_place", real)
    (stage,) = _stages(dl)
    assert (stage / engine._STAGE_MARKER).exists()            # it could not be removed: that was the hole
    kept = stage / engine._STAGE_KEPT
    assert kept.is_file()
    said = kept.read_text(encoding="utf-8")
    assert "keepme.excmp" in said and "complete" in said and "never" in said
    _age(stage, 2 * DAY)
    engine.extract_beside(_zip(dl / "other.zip", {"x.txt": "x"}), "folder", _ctx(tmp_path))
    assert (stage / "c" / "proj" / "a.txt").read_text() == "precious"
    assert (stage / "c" / "proj" / "b.txt").read_text() == "more"


def test_the_sweep_never_touches_a_folder_that_says_its_restore_is_complete(tmp_path):
    """Whatever else is in it, and however old: the "complete" file wins over the marker."""
    dl = tmp_path / "dl"
    stage = dl / "~x-0a1b2c"
    (stage / "c").mkdir(parents=True)
    (stage / "c" / "thesis.docx").write_text("the work")
    (stage / engine._STAGE_MARKER).write_text(engine._marker_text("x.zip"), encoding="utf-8")
    (stage / engine._STAGE_KEPT).write_text("anything at all")
    _age(stage, 400 * DAY)
    engine._sweep_stale_stages(dl)
    assert (stage / "c" / "thesis.docx").read_text() == "the work"


@needs_7z
@windows_only
def test_a_kept_restore_says_in_the_folder_itself_what_it_is(tmp_path, monkeypatch):
    dl = tmp_path / "dl"
    archive = _zip(dl / "bundle.zip", {"a.txt": "one"})
    held, real = [], engine._extract_foreign

    def wrapped(opened, out_dir, *a, **k):
        result = real(opened, out_dir, *a, **k)
        held.append(open(Path(out_dir) / "a.txt", "rb"))
        return result
    monkeypatch.setattr(engine, "_extract_foreign", wrapped)
    try:
        with pytest.raises(engine.RestoreNotPlacedError):
            engine.extract_beside(archive, "folder", _ctx(tmp_path))
    finally:
        held.pop().close()
    (stage,) = _stages(dl)
    assert sorted(p.name for p in stage.iterdir()) == sorted(["c", engine._STAGE_KEPT])
    said = (stage / engine._STAGE_KEPT).read_text(encoding="utf-8")
    assert "bundle.zip" in said and "move" in said.lower() and "delete" in said.lower()


# -- 2. what could not be removed stays recognisable ---------------------------------------------------------

@needs_7z
@windows_only
def test_a_failed_restore_that_cannot_be_fully_removed_keeps_its_marker_and_is_swept_later(tmp_path, monkeypatch):
    """The marker was deleted with everything else that could be, and the one file a scanner held was
    left in a folder nothing would ever recognise again."""
    dl = tmp_path / "dl"
    archive = _zip(dl / "bundle.zip", {"a.txt": "one", "sub/b.txt": "two"})
    held, real = [], engine._extract_foreign

    def failing(opened, out_dir, *a, **k):
        real(opened, out_dir, *a, **k)
        held.append(open(Path(out_dir) / "sub" / "b.txt", "rb"))
        raise ContainerError("7-Zip reported an error, or the person pressed Cancel")
    monkeypatch.setattr(engine, "_extract_foreign", failing)
    try:
        with pytest.raises(ContainerError):
            engine.extract_beside(archive, "folder", _ctx(tmp_path))
        (stage,) = _stages(dl)
        assert (stage / engine._STAGE_MARKER).is_file()       # still ours to clean up
        assert not (stage / engine._STAGE_KEPT).exists()      # and NOT a finished restore
        assert _names(stage / "c") == ["sub", "sub/b.txt"]
    finally:
        held.pop().close()
    _age(stage, 3 * DAY)
    engine._sweep_stale_stages(dl)
    assert sorted(p.name for p in dl.iterdir()) == ["bundle.zip"]


@windows_only
def test_a_sweep_that_meets_a_file_in_use_leaves_the_marker_for_the_next_sweep(tmp_path):
    """The marker's put-back, really exercised: the sweep's probe SUCCEEDS (nothing holds the marker),
    the removal then meets a held file, and the marker must be there, under its own name, afterwards."""
    dl = tmp_path / "dl"
    stage = dl / "~x-0a1b2c"
    (stage / "c" / "half").mkdir(parents=True)
    (stage / "c" / "half" / "f.bin").write_bytes(b"x" * 10)
    (stage / "c" / "g.bin").write_bytes(b"y")
    marker = stage / engine._STAGE_MARKER
    marker.write_text(engine._marker_text("x.zip"), encoding="utf-8")
    _age(stage, 2 * DAY)
    with open(stage / "c" / "half" / "f.bin", "rb"):
        engine._sweep_stale_stages(dl)
        assert marker.is_file() and sorted(p.name for p in stage.iterdir()) == sorted(["c", marker.name])
        assert _names(stage / "c") == ["half", "half/f.bin"]      # what could go, went
    engine._sweep_stale_stages(dl)
    assert not stage.exists()


@windows_only
def test_a_private_folder_in_use_is_not_swept_and_its_marker_is_untouched(tmp_path):
    dl = tmp_path / "dl"
    stage = dl / "~x-0a1b2c"
    (stage / "c").mkdir(parents=True)
    (stage / "c" / "f.bin").write_bytes(b"x")
    marker = stage / engine._STAGE_MARKER
    marker.write_text(engine._marker_text("x.zip"), encoding="utf-8")
    _age(stage, 5 * DAY)
    with open(marker, "r"):
        engine._sweep_stale_stages(dl)
    assert sorted(p.name for p in stage.iterdir()) == sorted(["c", marker.name])
    assert (stage / "c" / "f.bin").is_file()


# -- 5. a folder that only LOOKS like ours ------------------------------------------------------------------

@needs_7z
@pytest.mark.parametrize("exact_marker", [True, False])
def test_an_archive_that_brings_a_folder_shaped_like_a_private_folder_is_kept_together_and_not_swept(tmp_path, exact_marker):
    """``~x-abcdef\\<marker>`` and ``~x-abcdef\\c\\thesis.docx`` landed beside the archive on "Extract
    here", and the next extract there deleted the thesis."""
    dl = tmp_path / "dl"
    marker = engine._marker_text("pack.zip") if exact_marker else "x"
    archive = _zip(dl / "pack.zip", {"~x-abcdef/" + engine._STAGE_MARKER: marker,
                                     "~x-abcdef/c/thesis.docx": "the work"})
    result = engine.extract_beside(archive, "here", _ctx(tmp_path))
    assert result.out_dir == dl / "pack"                     # never straight into the shared folder
    assert not (dl / "~x-abcdef").exists()
    engine.extract_beside(_zip(dl / "second.zip", {"y.txt": "y"}), "folder", _ctx(tmp_path))
    assert (dl / "pack" / "~x-abcdef" / "c" / "thesis.docx").read_text() == "the work"


def test_an_archive_of_ours_with_such_a_folder_is_kept_together_too(tmp_path):
    dl = tmp_path / "dl"
    archive = _ours(tmp_path, dl, tree={"~x-abcdef/c/thesis.docx": "the work"})
    result = engine.extract_beside(archive, "here", _ctx(tmp_path))
    assert result.out_dir == dl / "one"
    assert (dl / "one" / "~x-abcdef" / "c" / "thesis.docx").read_text() == "the work"


@pytest.mark.parametrize("names", [["~x-abcdef/c/a.txt"], ["ok.txt", "~x-012345"], ["~X-ABCDEF/a.txt"]])
def test_a_top_level_name_shaped_like_a_private_folder_is_not_a_plain_path(names):
    assert engine._plain_top_names(names) is None


def test_a_similar_name_inside_a_folder_is_still_a_plain_path():
    assert engine._plain_top_names(["docs/~x-abcdef/a.txt", "~x-abcdefg/a.txt"]) == {"docs", "~x-abcdefg"}


@pytest.mark.parametrize("marker_text", ["x", "", "ExtremeCompressor is restoring", "something else entirely\n" * 3])
def test_a_marker_that_is_not_exactly_ours_never_gets_a_folder_swept(tmp_path, marker_text):
    dl = tmp_path / "dl"
    stage = dl / "~x-0a1b2c"
    (stage / "c").mkdir(parents=True)
    (stage / "c" / "thesis.docx").write_text("the work")
    (stage / engine._STAGE_MARKER).write_text(marker_text, encoding="utf-8")
    _age(stage, 30 * DAY)
    engine._sweep_stale_stages(dl)
    assert (stage / "c" / "thesis.docx").read_text() == "the work"


def test_the_marker_we_write_is_the_marker_the_sweep_accepts(tmp_path):
    archive = tmp_path / "dl" / "Résumé & notes.zip"
    archive.parent.mkdir()
    archive.write_bytes(b"x")
    stage = engine._claim_private_folder(archive)
    stage.discard()                                           # nothing in it: gone at once
    assert not stage.root.exists()
    stage = engine._claim_private_folder(archive)
    stage._release()                                          # as after a crash: marker there, nobody holding it
    assert engine._is_our_marker(stage.root / engine._STAGE_MARKER)
    _age(stage.root, 2 * DAY)
    engine._sweep_stale_stages(archive.parent)
    assert not stage.root.exists()


# -- 9. the size guard on a second restore over the same files ------------------------------------------------

def test_the_size_guard_still_counts_on_a_second_restore_over_the_same_files(tmp_path, monkeypatch):
    """What was in the destination is left out of the sum. On a second restore into the same folder
    "what was there" was the first restore's own files, so the guard measured nothing at all."""
    archive = _ours(tmp_path, tmp_path / "dl", tree={"big.bin": "z" * 200_000})
    out = tmp_path / "out"
    engine.extract_any(archive, out, _ctx(tmp_path))
    assert engine.extract_any(archive, out, _ctx(tmp_path)).verified == 1      # an honest re-restore still works
    monkeypatch.setattr(engine, "_STAGE_FLOOR_BYTES", -240_000)                # the budget is now below its output
    with pytest.raises(ContainerError) as err:
        engine.extract_any(archive, out, _ctx(tmp_path))
    assert "beyond" in str(err.value)


def test_a_second_restore_is_not_refused_for_the_persons_other_files(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "_STAGE_FLOOR_BYTES", 64 << 10)
    archive = _ours(tmp_path, tmp_path / "dl", tree={"big.bin": "z" * 200_000})
    out = tmp_path / "out"
    engine.extract_any(archive, out, _ctx(tmp_path))
    (out / "mine.bin").write_bytes(bytes(2 << 20))
    assert engine.extract_any(archive, out, _ctx(tmp_path)).verified == 1


# -- 10. a device name written with superscript digits --------------------------------------------------------

@pytest.mark.parametrize("name,folder", [("COM\u00b9.zip", "extracted COM\u00b9.zip"), ("lpt\u00b2.tar.gz", "extracted lpt\u00b2.tar.gz"),
                                         ("com\u00b3.report.7z", "extracted com\u00b3.report.7z")])
def test_the_new_folder_is_never_given_a_superscript_device_name(name, folder):
    assert engine.folder_name_for(Path("C:/somewhere") / name) == folder


def test_a_kept_restore_is_safe_even_when_its_note_cannot_be_written_and_its_marker_cannot_be_removed(tmp_path, monkeypatch):
    """The last hole in "never deleted": no note (the disk is full, say) AND the marker is held open.
    The marker's own text is then replaced, so it is no longer a marker any sweep accepts."""
    archive = tmp_path / "dl" / "bundle.zip"
    archive.parent.mkdir()
    archive.write_bytes(b"x")
    stage = engine._claim_private_folder(archive)
    (stage.content / "thesis.docx").write_text("the work")
    marker = stage.root / engine._STAGE_MARKER
    real_open = open

    def no_room_for_the_note(path, *a, **k):
        if Path(path).name == engine._STAGE_KEPT:
            raise OSError(28, "No space left on device")
        return real_open(path, *a, **k)
    monkeypatch.setattr(engine, "open", no_room_for_the_note, raising=False)
    with real_open(marker, "r"):                             # another program is reading it
        stage.keep("bundle.zip", False)
    assert not (stage.root / engine._STAGE_KEPT).exists()
    if marker.exists():
        assert not engine._is_our_marker(marker)
    _age(stage.root, 3 * DAY)
    engine._sweep_stale_stages(archive.parent)
    assert (stage.content / "thesis.docx").read_text() == "the work"
