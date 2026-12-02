"""The second adversarial review of the Explorer submenu's engine: each test here failed before its fix.

The private folder made "Extract here" safe for the person's other files, and brought faults of its own:

* a finished, verified restore was DELETED when another program (a virus scanner, the indexer, a preview
  pane) still had one fresh file open at the moment the folder was given its name, and what could not be
  deleted was left behind half gone;
* when putting the files in place went wrong half way and an item could not be taken back, the archive was
  split in two and the result said nothing;
* the "downloaded from the internet" mark was lost for a password-protected archive of ours and for every
  archive that is not ours.

Nothing here makes a Windows device-name file. No Qt.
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
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows sharing rules and streams")
ZONE = "[ZoneTransfer]" + chr(10) + "ZoneId=3" + chr(10)
STAGE = re.compile(r"^~x-[0-9a-f]{6}$")


@pytest.fixture(autouse=True)
def _no_waiting(monkeypatch):
    """The retries wait about four seconds in all; a test has no scanner to wait for."""
    monkeypatch.setattr(engine, "_RENAME_RETRY_DELAYS", (0.0, 0.0, 0.0))


def _ctx(tmp_path, log=None) -> StageContext:
    ctx = StageContext(temp_dir=tmp_path / "tmp")
    if log is not None:
        ctx.log_cb = lambda stage, line: log.append(line)
    return ctx


def _ours(tmp_path, where: Path, name="one", tree=None, password=None) -> Path:
    src = tmp_path / f"src-{name}"
    for rel, text in (tree or {"proj/a.txt": "hello"}).items():
        target = src / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    where.mkdir(parents=True, exist_ok=True)
    archive = where / f"{name}.excmp"
    engine.compress(sorted(src.iterdir()), archive, Profile("fast"), _ctx(tmp_path),
                    **({"password": password} if password else {}))
    return archive


def _zip(path: Path, entries: dict[str, str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in entries.items():
            z.writestr(name, text)
    return path


def _names(folder: Path) -> list[str]:
    return sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*"))


def _zone(path: Path) -> str | None:
    try:
        with open(str(path) + ":Zone.Identifier", "r") as f:
            return f.read()
    except OSError:
        return None


def _mark_downloaded(archive: Path) -> None:
    try:
        with open(str(archive) + ":Zone.Identifier", "w") as f:
            f.write(ZONE)
    except OSError:
        pytest.skip("this volume has no alternate data streams")


class _Scanner:
    """Holds one freshly restored file open the way a virus scanner or the indexer does: Windows then
    refuses to rename any folder above it."""

    def __init__(self, monkeypatch, pick: str) -> None:
        self.handles = []
        real = engine._extract_foreign

        def wrapped(opened, out_dir, *a, **k):
            result = real(opened, out_dir, *a, **k)
            self.handles.append(open(Path(out_dir) / pick, "rb"))
            return result
        monkeypatch.setattr(engine, "_extract_foreign", wrapped)

    def release(self) -> None:
        while self.handles:
            self.handles.pop().close()


# -- 2. a finished restore is never deleted because another program is looking at it -------------------

@needs_7z
@windows_only
@pytest.mark.parametrize("mode,pick", [("folder", "sub/b.txt"), ("here", "sub/b.txt"), ("here", "a.txt")])
def test_a_file_held_open_by_another_program_does_not_cost_the_finished_restore(tmp_path, monkeypatch, mode, pick):
    """It said "could not make a folder (Access is denied)", then deleted what it could of a complete
    restore and left ``~extracting-…\\sub\\b.txt`` behind."""
    dl = tmp_path / "dl"
    archive = _zip(dl / "bundle.zip", {"a.txt": "one", "sub/b.txt": "two"})
    (dl / "mine.txt").write_text("mine")
    scanner = _Scanner(monkeypatch, pick)
    try:
        with pytest.raises(engine.RestoreNotPlacedError) as err:
            engine.extract_beside(archive, mode, _ctx(tmp_path))
        (stage,) = [p for p in dl.iterdir() if STAGE.match(p.name)]
        kept = stage / "c"
        assert (kept / "a.txt").read_text() == "one" and (kept / "sub" / "b.txt").read_text() == "two"
        said = str(err.value)
        assert str(kept) in said and "restored" in said and "another program" in said
        assert chr(10) not in said
    finally:
        scanner.release()
    assert sorted(p.name for p in dl.iterdir()) == sorted(["bundle.zip", "mine.txt", stage.name])
    assert (dl / "mine.txt").read_text() == "mine"
    assert _names(kept) == ["a.txt", "sub", "sub/b.txt"]      # still whole after the other program let go
    # In place of the marker: a note that says what this folder is, and that stops every sweep.
    assert sorted(p.name for p in stage.iterdir()) == sorted(["c", engine._STAGE_KEPT])


@needs_7z
@windows_only
@pytest.mark.parametrize("mode,where", [("folder", "bundle"), ("here", "")])
def test_a_file_let_go_within_a_few_seconds_costs_nothing(tmp_path, monkeypatch, mode, where):
    """The usual case: the scanner is done in a moment. The rename is tried again and succeeds."""
    dl = tmp_path / "dl"
    archive = _zip(dl / "bundle.zip", {"a.txt": "one", "sub/b.txt": "two"})
    scanner = _Scanner(monkeypatch, "sub/b.txt")
    waits = []

    def sleep(seconds):
        waits.append(seconds)
        if len(waits) == 2:
            scanner.release()
    monkeypatch.setattr(engine, "_RENAME_RETRY_DELAYS", (0.01, 0.01, 0.01, 0.01))
    monkeypatch.setattr(engine, "_pause", sleep)
    try:
        result = engine.extract_beside(archive, mode, _ctx(tmp_path))
    finally:
        scanner.release()
    assert result.out_dir == (dl / where if where else dl) and result.note == ""
    assert (result.out_dir / "sub" / "b.txt").read_text() == "two"
    assert len(waits) >= 2 and not [p for p in dl.iterdir() if STAGE.match(p.name)]


def test_a_name_that_is_taken_is_never_waited_for(tmp_path, monkeypatch):
    """Only "in use" is worth trying again. "Already there" will not change, and must not be retried into."""
    monkeypatch.setattr(engine, "_pause", lambda s: pytest.fail("waited for a name that exists"))
    src, dst = tmp_path / "from.txt", tmp_path / "to.txt"
    src.write_text("new")
    dst.write_text("old")
    with pytest.raises(FileExistsError):
        engine._retry_rename(src, dst)
    assert dst.read_text() == "old"


# -- 3. an archive split by a failed take-back says so --------------------------------------------------

def _flaky_moves(monkeypatch, dl: Path, refuse_in: str, refuse_back: bool = True, refuse_folder: bool = False):
    real, calls = engine._rename_no_replace, []

    def flaky(src, dst):
        src, dst = Path(src), Path(dst)
        going_in = STAGE.match(src.parent.parent.name) and dst.parent == dl and src.parent.name == "c"
        coming_back = dst.parent.name == "c" and STAGE.match(dst.parent.parent.name)
        naming = src.name == "c" and STAGE.match(src.parent.name)
        calls.append(("in" if going_in else "back" if coming_back else "name" if naming else "?", dst.name))
        if (going_in and dst.name == refuse_in) or (coming_back and refuse_back) or (naming and refuse_folder):
            raise PermissionError(13, "The process cannot access the file because it is being used by another process")
        return real(src, dst)
    monkeypatch.setattr(engine, "_rename_no_replace", flaky)
    return calls


@needs_7z
def test_an_item_that_could_not_be_taken_back_is_named_in_the_result(tmp_path, monkeypatch):
    """a.txt went in, b.txt was refused, and a.txt could not be taken back. It reported
    ``out_dir=bundle, files_restored=3`` with a.txt lying beside the archive and not one word about it."""
    dl = tmp_path / "dl"
    archive = _zip(dl / "bundle.zip", {"a.txt": "one", "b.txt": "two", "c.txt": "three"})
    _flaky_moves(monkeypatch, dl, refuse_in="b.txt")
    log = []
    result = engine.extract_beside(archive, "here", _ctx(tmp_path, log))
    assert result.out_dir == dl / "bundle"
    assert _names(dl) == ["a.txt", "bundle", "bundle.zip", "bundle/b.txt", "bundle/c.txt"]
    assert "a.txt" in result.note and str(dl) in result.note and "bundle" in result.note
    assert "b.txt" not in result.note and chr(10) not in result.note
    assert any("a.txt" in line and "could not be moved back" in line for line in log)


@needs_7z
def test_when_nothing_can_be_put_in_place_the_error_names_every_stranded_item(tmp_path, monkeypatch):
    dl = tmp_path / "dl"
    archive = _zip(dl / "bundle.zip", {"a.txt": "one", "b.txt": "two", "c.txt": "three"})
    _flaky_moves(monkeypatch, dl, refuse_in="b.txt", refuse_folder=True)
    with pytest.raises(engine.RestoreNotPlacedError) as err:
        engine.extract_beside(archive, "here", _ctx(tmp_path))
    (stage,) = [p for p in dl.iterdir() if STAGE.match(p.name)]
    said = str(err.value)
    assert "a.txt" in said and str(dl) in said and str(stage / "c") in said
    assert sorted(p.name for p in (stage / "c").iterdir()) == ["b.txt", "c.txt"]
    assert (dl / "a.txt").read_text() == "one"                # stranded, said, and not deleted


@needs_7z
def test_a_take_back_that_works_leaves_no_note(tmp_path, monkeypatch):
    dl = tmp_path / "dl"
    archive = _zip(dl / "bundle.zip", {"a.txt": "one", "b.txt": "two"})
    _flaky_moves(monkeypatch, dl, refuse_in="b.txt", refuse_back=False)
    result = engine.extract_beside(archive, "here", _ctx(tmp_path))
    assert result.out_dir == dl / "bundle" and result.note == ""
    assert _names(dl) == ["bundle", "bundle.zip", "bundle/a.txt", "bundle/b.txt"]


# -- 4. the mark of the web follows the files on the one-click paths -------------------------------------

@needs_7z
@windows_only
@pytest.mark.parametrize("mode", ["here", "folder"])
def test_files_from_a_downloaded_zip_are_marked_as_downloaded(tmp_path, mode):
    """A downloaded zip's ``run.cmd`` came out with no mark, so Windows would run it without a word."""
    dl = tmp_path / "dl"
    dl.mkdir()
    archive = dl / "tool.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("run.cmd", "echo hi")
        z.writestr(zipfile.ZipInfo("sub/old.txt", date_time=(2001, 2, 3, 4, 5, 6)), "old")
    (dl / "mine.txt").write_text("mine")
    _mark_downloaded(archive)
    result = engine.extract_beside(archive, mode, _ctx(tmp_path))
    assert "ZoneId=3" in (_zone(result.out_dir / "run.cmd") or "")
    assert "ZoneId=3" in (_zone(result.out_dir / "sub" / "old.txt") or "")
    assert _zone(dl / "mine.txt") is None
    # Writing the mark must not cost the file the date it had in the archive.
    assert time.localtime((result.out_dir / "sub" / "old.txt").stat().st_mtime).tm_year == 2001


@needs_7z
@windows_only
def test_a_read_only_file_from_a_downloaded_zip_is_marked_and_stays_read_only(tmp_path):
    dl = tmp_path / "dl"
    dl.mkdir()
    archive = dl / "t.zip"
    with zipfile.ZipFile(archive, "w") as z:
        info = zipfile.ZipInfo("locked.txt", date_time=(2001, 2, 3, 4, 5, 6))
        info.external_attr = 0x01
        z.writestr(info, "old")
    _mark_downloaded(archive)
    engine.extract_beside(archive, "here", _ctx(tmp_path))
    out = dl / "locked.txt"
    try:
        assert "ZoneId=3" in (_zone(out) or "")
        assert out.stat().st_file_attributes & 0x01 and time.localtime(out.stat().st_mtime).tm_year == 2001
    finally:
        os.chmod(out, 0o666)


@windows_only
@pytest.mark.parametrize("how", ["folder", "here", "restore tab"])
def test_files_from_a_downloaded_protected_archive_of_ours_are_marked(tmp_path, how):
    """The restore was handed the decrypted temporary copy, which was never downloaded: no mark."""
    archive = _ours(tmp_path, tmp_path / "dl", password="pw-123456")
    _mark_downloaded(archive)
    if how == "restore tab":
        result = engine.extract_any(archive, tmp_path / "out", _ctx(tmp_path), "pw-123456")
    else:
        result = engine.extract_beside(archive, how, _ctx(tmp_path), "pw-123456")
    assert result.verified == 1
    assert "ZoneId=3" in (_zone(result.out_dir / "proj" / "a.txt") or "")


@needs_7z
@windows_only
def test_the_restore_tab_marks_a_downloaded_zips_files_in_a_new_folder_and_no_bystander_in_an_old_one(tmp_path):
    archive = _zip(tmp_path / "dl" / "tool.zip", {"run.cmd": "echo hi"})
    _mark_downloaded(archive)
    engine.extract_any(archive, tmp_path / "new", _ctx(tmp_path))
    assert "ZoneId=3" in (_zone(tmp_path / "new" / "run.cmd") or "")
    old = tmp_path / "old"
    old.mkdir()
    (old / "mine.txt").write_text("mine")
    engine.extract_any(archive, old, _ctx(tmp_path))
    assert _zone(old / "mine.txt") is None


# -- 5. the size guard counts what the last stage really produced ----------------------------------------

def test_the_size_guard_does_not_subtract_the_folders_files_from_something_measured_elsewhere(tmp_path, monkeypatch):
    """What was in the destination is left out of the sum only when the destination is what is being
    measured. Subtracted from anything else, 3 MiB of the person's own files hid 3 MiB of output."""
    from excmp.stages.zstdstage import ZstdStage
    archive = _ours(tmp_path, tmp_path / "dl", tree={"proj/a.txt": "hello " * 2000})
    dest = tmp_path / "existing"
    dest.mkdir()
    (dest / "bystander.bin").write_bytes(bytes(3 << 20))
    elsewhere = tmp_path / "elsewhere.bin"
    real = ZstdStage.extract

    def extract(self, src, dst, ctx):
        real(self, src, dst, ctx)
        elsewhere.write_bytes(bytes(3 << 20))
        return elsewhere                                     # the stage says: THIS is what I produced
    monkeypatch.setattr(ZstdStage, "extract", extract)
    monkeypatch.setattr(engine, "_STAGE_FLOOR_BYTES", 64 << 10)
    with pytest.raises(ContainerError) as err:
        engine.extract(archive, dest, _ctx(tmp_path))
    assert "beyond" in str(err.value)


# -- 6 and 7. the private folder: a short name, a marker, and a sweep of what a crash left ---------------

@needs_7z
def test_the_private_folder_has_a_short_name_a_marker_and_is_gone_afterwards(tmp_path, monkeypatch):
    archive = _zip(tmp_path / "dl" / "bundle.zip", {"a.txt": "one"})
    seen = {}
    real = engine._extract_foreign

    def spy(opened, out_dir, *a, **k):
        out_dir = Path(out_dir)
        seen["content"] = out_dir
        seen["beside"] = sorted(p.name for p in out_dir.parent.iterdir())
        return real(opened, out_dir, *a, **k)
    monkeypatch.setattr(engine, "_extract_foreign", spy)
    engine.extract_beside(archive, "folder", _ctx(tmp_path))
    stage = seen["content"].parent
    assert stage.parent == archive.parent and STAGE.match(stage.name) and seen["content"].name == "c"
    assert len(str(seen["content"])) - len(str(archive.parent)) <= 12      # it was 21 characters of path
    assert set(seen["beside"]) == {"c", engine._STAGE_MARKER}
    assert sorted(p.name for p in archive.parent.iterdir()) == ["bundle", "bundle.zip"]


def _old_stage(parent: Path, name: str, age_s: float, marker: bool = True) -> Path:
    stage = parent / name
    (stage / "c" / "half").mkdir(parents=True)
    (stage / "c" / "half" / "file.bin").write_bytes(b"x" * 100)
    if marker:
        mark = stage / engine._STAGE_MARKER
        mark.write_text(engine._marker_text("killed.zip"), encoding="utf-8")
        then = time.time() - age_s
        os.utime(mark, (then, then))
    return stage


@needs_7z
def test_a_private_folder_a_crash_left_more_than_a_day_ago_is_swept_by_the_next_extract_there(tmp_path):
    dl = tmp_path / "dl"
    archive = _zip(dl / "bundle.zip", {"a.txt": "one"})
    stale = _old_stage(dl, "~x-0a1b2c", age_s=2 * 86400)
    fresh = _old_stage(dl, "~x-3d4e5f", age_s=3600)                      # may be another window's, running now
    unmarked = _old_stage(dl, "~x-aaaaaa", age_s=0, marker=False)        # a kept restore, or not ours at all
    not_ours = [_old_stage(dl, name, age_s=2 * 86400) for name in
                ("~x-zzzzzz", "~x-0a1b2c3", "x-0a1b2c", "~extracting-0a1b2c3d", "My ~x-0a1b2c")]
    lookalike = dl / "~x-ffffff"
    lookalike.write_text("a FILE with a stage's name")
    engine.extract_beside(archive, "folder", _ctx(tmp_path))
    assert not stale.exists()
    for kept in (fresh, unmarked, *not_ours):
        assert (kept / "c" / "half" / "file.bin").is_file(), kept.name
    assert lookalike.read_text() == "a FILE with a stage's name"


@windows_only
def test_a_private_folder_that_is_in_use_is_never_swept_however_old(tmp_path):
    """A restore that takes longer than a day is still a restore: its marker is held open while it runs."""
    dl = tmp_path / "dl"
    dl.mkdir()
    live = _old_stage(dl, "~x-0a1b2c", age_s=5 * 86400)
    with open(live / engine._STAGE_MARKER, "r"):
        engine._sweep_stale_stages(dl)
        assert (live / "c" / "half" / "file.bin").is_file()
    assert (live / engine._STAGE_MARKER).is_file()            # refused, so never moved (the put-back when the
    # probe SUCCEEDS and the removal then meets a file in use is in test_explorer_verbs_review3.py)
    engine._sweep_stale_stages(dl)
    assert not live.exists()


def test_the_sweep_survives_a_folder_it_cannot_read(tmp_path):
    engine._sweep_stale_stages(tmp_path / "not there")
