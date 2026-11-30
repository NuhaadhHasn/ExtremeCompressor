"""Compare a folder with an archive: "is this folder still exactly what is inside this archive?"

`verify --deep --source DIR` could already re-read the originals, but only after a full restore of the archive, only
when handed the PARENT of what was archived, and with three lists of strings for an answer. This is the question by
itself: the archive's ledger already holds every file's size and SHA-256, so nothing is unpacked and only the folder
is read.

Every archive here is a real one, made with `engine.compress` at Fast (zstd, in process, so nothing external is
needed).
"""

from __future__ import annotations

import hashlib
import os
import sys
import threading
import zipfile
from pathlib import Path

import pytest

from excmp import compare, engine
from excmp.manifest import ContainerError
from excmp.planner import Profile
from excmp.stages.base import StageContext, StageError

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows file system behaviour")


def _tree(root: Path) -> Path:
    (root / "sub" / "deep").mkdir(parents=True)
    (root / "a.txt").write_text("alpha " * 4000, encoding="utf-8")
    (root / "b.bin").write_bytes(bytes((i * 97 + 3) % 256 for i in range(30_000)))
    (root / "sub" / "c.txt").write_text("gamma " * 3000, encoding="utf-8")
    (root / "sub" / "deep" / "d.txt").write_text("delta " * 2000, encoding="utf-8")
    return root


def _ctx(tmp_path: Path) -> StageContext:
    return StageContext(temp_dir=tmp_path / "t")


@pytest.fixture
def made(tmp_path):
    """(the archived folder, its archive)."""
    src = _tree(tmp_path / "photos")
    arc = tmp_path / "photos.excmp"
    engine.compress([src], arc, Profile.FAST, _ctx(tmp_path))
    return src, arc


def _snapshot(root: Path) -> dict[str, tuple[int, int, str]]:
    """Every file under ``root``: size, mtime and SHA-256. What "nothing was modified" means."""
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            st = p.stat()
            out[p.relative_to(root).as_posix()] = (st.st_size, st.st_mtime_ns,
                                                   hashlib.sha256(p.read_bytes()).hexdigest())
    return out


def _by_name(result) -> dict[str, compare.CompareEntry]:
    return {e.name: e for e in result.entries}


# --------------------------------------------------------------------------------------------------------------------
# the answer
# --------------------------------------------------------------------------------------------------------------------

def test_an_untouched_folder_is_identical(made, tmp_path):
    src, arc = made
    result = engine.compare_folder(arc, src, _ctx(tmp_path))
    assert result.identical and result.complete
    assert (result.same, result.changed, result.missing, result.extra, result.unreadable) == (4, 0, 0, 0, 0)
    assert result.entries == []
    assert result.files_in_archive == 4


def test_the_folder_may_be_the_archived_folder_or_the_one_that_holds_it(made, tmp_path):
    """A ledger key is `<input name>/<path inside it>`. People will point at either folder, and both are right."""
    src, arc = made
    inside = engine.compare_folder(arc, src, _ctx(tmp_path))
    parent = engine.compare_folder(arc, src.parent, _ctx(tmp_path))
    assert inside.layout == compare.INSIDE and inside.identical
    assert parent.layout == compare.PARENT and parent.identical
    assert inside.same == parent.same == 4


def test_a_renamed_copy_of_the_archived_folder_still_compares(made, tmp_path):
    """Restored somewhere else under another name: the name of the folder is not part of the question."""
    src, arc = made
    moved = tmp_path / "elsewhere" / "holiday-2024"
    moved.parent.mkdir()
    src.rename(moved)
    result = engine.compare_folder(arc, moved, _ctx(tmp_path))
    assert result.layout == compare.INSIDE and result.identical


def test_one_changed_byte_is_a_changed_file(made, tmp_path):
    src, arc = made
    victim = src / "sub" / "c.txt"
    raw = bytearray(victim.read_bytes())
    raw[100] ^= 0x01                                   # same size, one bit
    victim.write_bytes(bytes(raw))

    result = engine.compare_folder(arc, src, _ctx(tmp_path))
    assert not result.identical
    assert (result.same, result.changed, result.missing, result.extra) == (3, 1, 0, 0)
    entry = _by_name(result)["photos/sub/c.txt"]
    assert entry.status == compare.CHANGED
    assert entry.archive_size == entry.folder_size == len(raw)
    assert "same size" in entry.detail


def test_a_changed_size_is_reported_with_both_sizes(made, tmp_path):
    src, arc = made
    (src / "a.txt").write_text("much shorter", encoding="utf-8")
    result = engine.compare_folder(arc, src, _ctx(tmp_path))
    entry = _by_name(result)["photos/a.txt"]
    assert entry.status == compare.CHANGED
    assert entry.archive_size == len("alpha " * 4000)
    assert entry.folder_size == len("much shorter")


def test_a_changed_file_says_which_side_is_newer(made, tmp_path):
    """The manifest records each file's modified time (K2), so a difference can be dated."""
    src, arc = made
    newer, older, rotted = src / "a.txt", src / "b.bin", src / "sub" / "c.txt"
    then = newer.stat().st_mtime_ns

    newer.write_text("edited later", encoding="utf-8")
    os.utime(newer, ns=(then + 60 * 10**9, then + 60 * 10**9))
    older.write_bytes(b"an older copy put back")
    os.utime(older, ns=(then - 3600 * 10**9, then - 3600 * 10**9))
    stamp = rotted.stat().st_mtime_ns
    raw = bytearray(rotted.read_bytes())
    raw[7] ^= 0x40
    rotted.write_bytes(bytes(raw))
    os.utime(rotted, ns=(stamp, stamp))                # the content changed and the date did not

    close = src / "sub" / "deep" / "d.txt"
    near = close.stat().st_mtime_ns + 10**9             # a second later: FAT could not tell these apart
    close.write_text("edited within a second", encoding="utf-8")
    os.utime(close, ns=(near, near))

    by = _by_name(engine.compare_folder(arc, src, _ctx(tmp_path)))
    assert by["photos/a.txt"].newer == compare.NEWER_FOLDER
    assert by["photos/b.bin"].newer == compare.NEWER_ARCHIVE
    assert by["photos/sub/c.txt"].newer == compare.NEWER_NEITHER
    assert by["photos/sub/deep/d.txt"].newer == "", "a gap that small names neither side"


def test_a_deleted_file_is_missing_and_a_new_one_is_only_in_the_folder(made, tmp_path):
    src, arc = made
    (src / "sub" / "deep" / "d.txt").unlink()
    (src / "sub" / "new.txt").write_text("written after the archive", encoding="utf-8")

    result = engine.compare_folder(arc, src, _ctx(tmp_path))
    assert (result.same, result.changed, result.missing, result.extra) == (3, 0, 1, 1)
    by = _by_name(result)
    assert by["photos/sub/deep/d.txt"].status == compare.MISSING
    assert by["photos/sub/deep/d.txt"].archive_size == len("delta " * 2000)
    assert by["photos/sub/new.txt"].status == compare.EXTRA
    assert by["photos/sub/new.txt"].folder_size == len("written after the archive")
    assert not result.identical and result.complete


def test_the_parent_layout_reports_the_same_differences(made, tmp_path):
    src, arc = made
    (src / "a.txt").unlink()
    (src / "extra.txt").write_text("x", encoding="utf-8")
    result = engine.compare_folder(arc, src.parent, _ctx(tmp_path))
    assert result.layout == compare.PARENT
    by = _by_name(result)
    assert by["photos/a.txt"].status == compare.MISSING
    assert by["photos/extra.txt"].status == compare.EXTRA


def test_other_things_beside_the_archived_folder_are_counted_not_compared(made, tmp_path):
    """Point at the folder that HOLDS what was archived (a Desktop, say) and everything else in it is none of this
    archive's business: it is not walked and not called "only in the folder", but it is said how much was left out."""
    src, arc = made
    (tmp_path / "unrelated").mkdir()
    (tmp_path / "unrelated" / "big.txt").write_text("not ours", encoding="utf-8")
    result = engine.compare_folder(arc, tmp_path, _ctx(tmp_path))
    assert result.layout == compare.PARENT
    assert result.identical
    assert result.extra == 0
    assert result.outside >= 2                          # "unrelated" and the archive file itself, at least


def test_nothing_in_the_folder_or_the_archive_is_modified(made, tmp_path):
    src, arc = made
    (src / "a.txt").write_text("changed", encoding="utf-8")
    (src / "new.txt").write_text("new", encoding="utf-8")
    before, arc_before = _snapshot(src), (arc.stat().st_size, arc.stat().st_mtime_ns, arc.read_bytes())
    listing_before = sorted(p.name for p in tmp_path.iterdir())

    ctx = _ctx(tmp_path)
    engine.compare_folder(arc, src, ctx)

    assert _snapshot(src) == before
    assert (arc.stat().st_size, arc.stat().st_mtime_ns, arc.read_bytes()) == arc_before
    assert sorted(p.name for p in tmp_path.iterdir()) == listing_before
    assert list(ctx.temp_dir.iterdir()) == [], "the comparison left work files behind"


def test_the_payload_is_never_unpacked(made, tmp_path, monkeypatch):
    """The ledger holds each file's size and SHA-256, so the archive's data is not needed at all."""
    src, arc = made

    def boom(*a, **k):
        raise AssertionError("the comparison unpacked the archive")

    monkeypatch.setattr(engine, "extract", boom)
    monkeypatch.setattr(engine, "_extract", boom)
    monkeypatch.setattr(engine, "extract_stored", boom)
    monkeypatch.setattr(engine, "read_container", boom)
    assert engine.compare_folder(arc, src, _ctx(tmp_path)).identical


def test_files_are_hashed_in_pieces_never_read_whole(made, tmp_path, monkeypatch):
    src, arc = made
    reads: list[int] = []
    real_open = open

    class Spy:
        def __init__(self, fh):
            self._fh = fh

        def read(self, n=-1):
            reads.append(n)
            return self._fh.read(n)

        def readinto(self, buf):
            reads.append(len(buf))
            return self._fh.readinto(buf)

        def __getattr__(self, name):
            return getattr(self._fh, name)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self._fh.close()

    def spy_open(path, mode="r", *a, **k):
        fh = real_open(path, mode, *a, **k)
        return Spy(fh) if "b" in mode and str(path).replace("\\\\?\\", "").startswith(str(src)) else fh

    monkeypatch.setattr(compare, "open", spy_open, raising=False)
    monkeypatch.setattr(compare, "_CHUNK", 4096)
    assert engine.compare_folder(arc, src, _ctx(tmp_path)).identical
    assert reads, "no file was read through the module's open"
    assert all(0 < n <= 4096 for n in reads), "a file was read in one piece"


# --------------------------------------------------------------------------------------------------------------------
# which folder is it?
# --------------------------------------------------------------------------------------------------------------------

def test_several_inputs_can_only_be_compared_through_the_folder_that_holds_them(tmp_path):
    one, two = _tree(tmp_path / "one"), _tree(tmp_path / "two")
    solo = tmp_path / "solo.txt"
    solo.write_text("on its own " * 500, encoding="utf-8")
    arc = tmp_path / "several.excmp"
    engine.compress([one, two, solo], arc, Profile.FAST, _ctx(tmp_path))

    result = engine.compare_folder(arc, tmp_path, _ctx(tmp_path))
    assert result.layout == compare.PARENT and result.identical and result.same == 9

    with pytest.raises(ValueError, match="several"):
        engine.compare_folder(arc, one, _ctx(tmp_path), layout=compare.INSIDE)


def test_a_single_file_archive_compares_with_the_folder_that_holds_the_file(tmp_path):
    solo = tmp_path / "docs" / "report.txt"
    solo.parent.mkdir()
    solo.write_text("one file " * 900, encoding="utf-8")
    (solo.parent / "other.txt").write_text("not archived", encoding="utf-8")
    arc = tmp_path / "report.excmp"
    engine.compress([solo], arc, Profile.FAST, _ctx(tmp_path))

    result = engine.compare_folder(arc, solo.parent, _ctx(tmp_path))
    assert result.layout == compare.PARENT
    assert result.identical and result.same == 1 and result.extra == 0
    assert result.outside == 1                          # other.txt: beside the archived file, not part of it

    solo.write_text("edited", encoding="utf-8")
    assert engine.compare_folder(arc, solo.parent, _ctx(tmp_path)).changed == 1


def test_it_says_so_when_it_cannot_tell_which_folder_was_archived(tmp_path):
    """`photos/photos/…` inside a folder that is itself called photos and holds a copy of both: either reading finds
    files, so neither is picked silently."""
    src = tmp_path / "photos"
    (src / "photos").mkdir(parents=True)
    (src / "photos" / "x.txt").write_text("inner " * 700, encoding="utf-8")
    (src / "top.txt").write_text("outer " * 700, encoding="utf-8")
    arc = tmp_path / "photos.excmp"
    engine.compress([src], arc, Profile.FAST, _ctx(tmp_path))      # keys: photos/top.txt, photos/photos/x.txt

    # a folder in which BOTH readings find some of the archive's files
    (src / "photos" / "top.txt").write_text("outer " * 700, encoding="utf-8")
    with pytest.raises(compare.AmbiguousFolderError) as exc:
        engine.compare_folder(arc, src, _ctx(tmp_path))
    assert "photos" in str(exc.value)

    # and it can be told which
    inside = engine.compare_folder(arc, src, _ctx(tmp_path), layout=compare.INSIDE)
    assert inside.layout == compare.INSIDE and inside.same == 2 and inside.extra == 1
    as_parent = engine.compare_folder(arc, src, _ctx(tmp_path), layout=compare.PARENT)
    assert as_parent.layout == compare.PARENT and as_parent.same == 1 and as_parent.missing == 1


def test_a_folder_that_shares_nothing_with_the_archive_is_all_missing_and_all_extra(made, tmp_path):
    src, arc = made
    other = tmp_path / "other"
    other.mkdir()
    (other / "z.txt").write_text("unrelated", encoding="utf-8")
    result = engine.compare_folder(arc, other, _ctx(tmp_path))
    assert (result.same, result.missing, result.extra) == (0, 4, 1)
    assert not result.identical


def test_an_empty_folder_is_everything_missing(made, tmp_path):
    src, arc = made
    empty = tmp_path / "empty"
    empty.mkdir()
    result = engine.compare_folder(arc, empty, _ctx(tmp_path))
    assert (result.same, result.missing, result.extra) == (0, 4, 0)


# --------------------------------------------------------------------------------------------------------------------
# empty folders
# --------------------------------------------------------------------------------------------------------------------

def test_empty_folders_are_part_of_the_comparison(tmp_path):
    src = _tree(tmp_path / "proj")
    (src / "hollow").mkdir()                            # archived as an empty folder
    arc = tmp_path / "proj.excmp"
    engine.compress([src], arc, Profile.FAST, _ctx(tmp_path))
    assert engine.compare_folder(arc, src, _ctx(tmp_path)).identical

    (src / "hollow").rmdir()
    (src / "sub" / "fresh").mkdir()
    result = engine.compare_folder(arc, src, _ctx(tmp_path))
    by = _by_name(result)
    assert (result.missing_dirs, result.extra_dirs) == (1, 1)
    assert by["proj/hollow/"].status == compare.MISSING and by["proj/hollow/"].is_dir
    assert by["proj/sub/fresh/"].status == compare.EXTRA and by["proj/sub/fresh/"].is_dir
    assert result.same == 4 and not result.identical


def test_an_empty_folder_that_now_holds_a_file_is_not_missing(tmp_path):
    src = _tree(tmp_path / "proj")
    (src / "hollow").mkdir()
    arc = tmp_path / "proj.excmp"
    engine.compress([src], arc, Profile.FAST, _ctx(tmp_path))
    (src / "hollow" / "now.txt").write_text("filled in", encoding="utf-8")
    result = engine.compare_folder(arc, src, _ctx(tmp_path))
    assert (result.missing_dirs, result.extra_dirs, result.extra) == (0, 0, 1)


# --------------------------------------------------------------------------------------------------------------------
# files that cannot be read, links, long paths, capitals
# --------------------------------------------------------------------------------------------------------------------

@windows_only
def test_a_locked_file_is_could_not_be_read_never_changed(made, tmp_path):
    from tests.test_locked_files import DenyAll

    src, arc = made
    with DenyAll(src / "b.bin"):
        result = engine.compare_folder(arc, src, _ctx(tmp_path))
    assert (result.same, result.changed, result.unreadable) == (3, 0, 1)
    entry = _by_name(result)["photos/b.bin"]
    assert entry.status == compare.UNREADABLE
    assert "in use" in entry.detail
    assert not result.complete
    assert not result.identical, "a file nobody could read cannot be called identical"


@windows_only
def test_a_locked_file_of_another_size_is_changed_all_the_same(made, tmp_path):
    """Its size is read from the directory without opening it, and a different size is a different file."""
    from tests.test_locked_files import DenyAll

    src, arc = made
    (src / "b.bin").write_bytes(b"shorter now")
    with DenyAll(src / "b.bin"):
        result = engine.compare_folder(arc, src, _ctx(tmp_path))
    assert (result.changed, result.unreadable) == (1, 0)


@windows_only
def test_a_junction_is_not_followed_out_of_the_folder(made, tmp_path):
    """A junction inside the folder that leads somewhere else: nothing behind it is read or listed, and it is said."""
    import _winapi

    src, arc = made
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("not in the folder at all", encoding="utf-8")
    link = src / "sub" / "elsewhere"
    _winapi.CreateJunction(str(outside), str(link))
    try:
        seen: list[str] = []
        result = engine.compare_folder(arc, src, _ctx(tmp_path), on_entry=lambda e: seen.append(e.name))
    finally:
        os.rmdir(link)                                  # unlinks the junction; its target is not touched
    assert (outside / "secret.txt").is_file()
    assert result.links_skipped == 1
    assert result.extra == 0 and not any("secret" in name for name in seen)
    assert result.same == 4 and result.identical
    assert any("link" in note for note in result.notes)


@windows_only
def test_archived_files_now_behind_a_junction_could_not_be_compared(made, tmp_path):
    """The folder `sub` was swapped for a junction to a copy: its files are not followed, so they are not called
    missing and not called identical either."""
    import shutil

    import _winapi

    src, arc = made
    real = tmp_path / "real-sub"
    shutil.move(str(src / "sub"), str(real))
    _winapi.CreateJunction(str(real), str(src / "sub"))
    try:
        result = engine.compare_folder(arc, src, _ctx(tmp_path))
    finally:
        os.rmdir(src / "sub")
    assert (result.same, result.missing, result.unreadable) == (2, 0, 2)
    assert "link" in _by_name(result)["photos/sub/c.txt"].detail
    assert not result.complete and not result.identical


@windows_only
def test_a_path_longer_than_260_characters_is_compared(tmp_path):
    src = tmp_path / "long"
    deep = "\\\\?\\" + str(src.resolve())
    for i in range(12):
        deep = os.path.join(deep, f"a-folder-name-that-is-rather-long-{i:02d}")
    os.makedirs(deep)
    target = os.path.join(deep, "the-file.txt")
    assert len(target) > 300
    with open(target, "w", encoding="utf-8") as fh:
        fh.write("far down " * 500)
    (src / "near.txt").write_text("near the top " * 300, encoding="utf-8")

    rel = "long/" + "/".join(f"a-folder-name-that-is-rather-long-{i:02d}" for i in range(12)) + "/the-file.txt"
    ledger = {
        rel: {"size": 4500, "sha256": hashlib.sha256(b"far down " * 500).hexdigest()},
        "long/near.txt": {"size": 3900, "sha256": hashlib.sha256(b"near the top " * 300).hexdigest()},
    }
    try:
        result = compare.compare_ledger(ledger, [], src)
        assert result.identical and result.same == 2, result.entries

        with open(target, "a", encoding="utf-8") as fh:
            fh.write("!")
        result = compare.compare_ledger(ledger, [], src)
        assert result.changed == 1 and _by_name(result)[rel].folder_size == 4501
    finally:
        import shutil
        shutil.rmtree("\\\\?\\" + str(src.resolve()))


@windows_only
def test_a_name_that_differs_only_by_capitals_is_matched_and_said(made, tmp_path):
    """Windows calls `A.TXT` and `a.txt` one file, and so would a restore over this folder."""
    src, arc = made
    (src / "a.txt").rename(src / "A.TXT")
    result = engine.compare_folder(arc, src, _ctx(tmp_path))
    assert (result.same, result.missing, result.extra) == (4, 0, 0)
    assert result.case_only == 1
    assert any("capital" in note for note in result.notes)


def test_two_archived_names_that_collide_on_windows_are_not_both_matched_by_one_file(tmp_path):
    """An archive made where `Readme.txt` and `README.TXT` are two files, compared with a folder that can only hold
    one of them: one matches, the other is missing. Looking each name up on disk would have found the same file twice
    and called both present."""
    folder = tmp_path / "proj"
    folder.mkdir()
    body = b"the one that exists " * 100
    (folder / "Readme.txt").write_bytes(body)
    ledger = {
        "proj/Readme.txt": {"size": len(body), "sha256": hashlib.sha256(body).hexdigest()},
        "proj/README.TXT": {"size": len(body), "sha256": hashlib.sha256(body).hexdigest()},
    }
    result = compare.compare_ledger(ledger, [], folder)
    assert (result.same, result.missing, result.extra) == (1, 1, 0)
    assert _by_name(result)["proj/README.TXT"].status == compare.MISSING


def test_a_hostile_ledger_name_never_reaches_the_file_system(tmp_path):
    """Ledger keys come out of the archive. Only names found by walking the folder are ever opened, so `../secret`
    is simply a file the folder does not have."""
    folder = tmp_path / "proj"
    folder.mkdir()
    secret = tmp_path / "secret.txt"
    secret.write_text("outside the folder", encoding="utf-8")
    digest = hashlib.sha256(secret.read_bytes()).hexdigest()
    ledger = {"proj/../secret.txt": {"size": secret.stat().st_size, "sha256": digest},
              "../secret.txt": {"size": secret.stat().st_size, "sha256": digest}}
    for layout in (compare.AUTO, compare.PARENT):
        result = compare.compare_ledger(ledger, [], folder, layout=layout)
        assert result.same == 0 and result.missing == 2


# --------------------------------------------------------------------------------------------------------------------
# big trees, progress, cancel
# --------------------------------------------------------------------------------------------------------------------

def test_every_file_is_streamed_but_only_differences_are_kept_and_those_are_capped(tmp_path):
    folder = tmp_path / "many"
    folder.mkdir()
    ledger = {}
    for i in range(60):
        body = f"file {i}".encode()
        (folder / f"f{i:03d}.txt").write_bytes(body if i % 2 else body + b"!")      # every even one differs
        ledger[f"many/f{i:03d}.txt"] = {"size": len(body), "sha256": hashlib.sha256(body).hexdigest()}

    streamed: list[compare.CompareEntry] = []
    result = compare.compare_ledger(ledger, [], folder, on_entry=streamed.append, max_listed=10)

    assert len(streamed) == 60, "every file is reported as it is compared"
    assert sum(e.status == compare.SAME for e in streamed) == 30
    assert (result.same, result.changed) == (30, 30), "the totals are exact whatever the cap"
    assert len(result.entries) == 10 and result.not_listed == 20
    assert all(e.status != compare.SAME for e in result.entries), "matching files are counted, never stored"


def test_progress_reaches_100_and_never_goes_back(made, tmp_path):
    src, arc = made
    ctx = _ctx(tmp_path)
    seen: list[tuple[str, float]] = []
    ctx.progress_cb = lambda stage, pct: seen.append((stage, pct))
    counts: list[tuple[int, int]] = []
    engine.compare_folder(arc, src, ctx, on_progress=lambda done, total, b, bt: counts.append((done, total)))
    assert {stage for stage, _ in seen} == {"compare"}
    pcts = [pct for _, pct in seen]
    assert pcts == sorted(pcts) and pcts[-1] == 100.0
    assert counts[-1] == (4, 4)


def test_cancel_stops_it_in_the_middle_of_a_file(made, tmp_path, monkeypatch):
    src, arc = made
    ctx = _ctx(tmp_path)
    monkeypatch.setattr(compare, "_CHUNK", 1024)
    reads = 0

    def on_progress(*_):
        nonlocal reads
        reads += 1

    monkeypatch.setattr(compare, "_PROGRESS_EVERY_S", 0.0)
    cancel_after = threading.Event()

    def progress(stage, pct):
        if pct > 0:
            ctx.cancel.set()
            cancel_after.set()

    ctx.progress_cb = progress
    with pytest.raises(StageError, match="cancelled"):
        engine.compare_folder(arc, src, ctx, on_progress=on_progress)
    assert cancel_after.is_set()
    assert list(ctx.temp_dir.iterdir()) == []


def test_cancelled_before_it_starts_reads_nothing(made, tmp_path):
    src, arc = made
    ctx = _ctx(tmp_path)
    ctx.cancel.set()
    with pytest.raises(StageError, match="cancelled"):
        engine.compare_folder(arc, src, ctx)


# --------------------------------------------------------------------------------------------------------------------
# the way it will be used: a restored copy, an archive in parts, a folder that will not open
# --------------------------------------------------------------------------------------------------------------------

def test_a_restore_of_the_archive_compares_identical_to_it(made, tmp_path):
    """The round trip a person makes: restore somewhere, then ask whether the restored folder is the archive."""
    src, arc = made
    dest = tmp_path / "restored"
    engine.extract(arc, dest, _ctx(tmp_path))

    as_parent = engine.compare_folder(arc, dest, _ctx(tmp_path))
    as_inside = engine.compare_folder(arc, dest / "photos", _ctx(tmp_path))
    assert as_parent.identical and as_parent.layout == compare.PARENT and as_parent.outside == 0
    assert as_inside.identical and as_inside.layout == compare.INSIDE


def test_an_archive_in_parts_is_compared_from_its_first_part(made, tmp_path):
    from excmp.volumes import split_file, write_parts_sidecar

    src, arc = made
    digests: dict[str, str] = {}
    parts = split_file(arc, max(1, arc.stat().st_size // 3), digests)
    write_parts_sidecar(parts, digests)
    arc.unlink()

    ctx = _ctx(tmp_path)
    result = engine.compare_folder(parts[0], src, ctx)
    assert result.identical and result.same == 4
    assert list(ctx.temp_dir.iterdir()) == [], "the joined copy was left behind"


def test_a_folder_inside_that_will_not_open_is_not_called_missing(tmp_path, monkeypatch):
    folder = tmp_path / "proj"
    (folder / "shut").mkdir(parents=True)
    body = b"readable " * 50
    (folder / "open.txt").write_bytes(body)
    (folder / "shut" / "hidden.txt").write_bytes(body)
    digest = hashlib.sha256(body).hexdigest()
    ledger = {"proj/open.txt": {"size": len(body), "sha256": digest},
              "proj/shut/hidden.txt": {"size": len(body), "sha256": digest}}
    real = os.scandir

    def scandir(path):
        if str(path).endswith("shut"):
            raise PermissionError(13, "Access is denied", str(path))
        return real(path)

    monkeypatch.setattr(compare.os, "scandir", scandir)
    result = compare.compare_ledger(ledger, [], folder)
    assert (result.same, result.missing, result.unreadable, result.folders_unreadable) == (1, 0, 1, 1)
    assert "could not be opened" in _by_name(result)["proj/shut/hidden.txt"].detail
    assert not result.complete and not result.identical
    assert any("could not be opened" in note for note in result.notes)


def test_a_folder_that_will_not_open_at_all_is_said_plainly(tmp_path, monkeypatch):
    folder = tmp_path / "proj"
    folder.mkdir()

    def scandir(path):
        raise PermissionError(13, "Access is denied", str(path))

    monkeypatch.setattr(compare.os, "scandir", scandir)
    ledger = {"proj/a.txt": {"size": 1, "sha256": "0" * 64}}
    with pytest.raises(ValueError, match="could not be opened") as exc:
        compare.compare_ledger(ledger, [], folder)
    assert "Errno" not in str(exc.value) and "WinError" not in str(exc.value)


# --------------------------------------------------------------------------------------------------------------------
# what it refuses
# --------------------------------------------------------------------------------------------------------------------

def test_somebody_elses_archive_is_refused_in_plain_words(tmp_path):
    src = _tree(tmp_path / "src")
    foreign = tmp_path / "plain.zip"
    with zipfile.ZipFile(foreign, "w") as zf:
        zf.write(src / "a.txt", "src/a.txt")
    with pytest.raises(ContainerError) as exc:
        engine.compare_folder(foreign, src, _ctx(tmp_path))
    message = str(exc.value)
    assert "not made by ExtremeCompressor" in message and "fingerprints" in message
    assert "Traceback" not in message


def test_a_missing_archive_and_a_missing_folder_are_each_said(made, tmp_path):
    src, arc = made
    with pytest.raises(ContainerError, match="does not exist"):
        engine.compare_folder(tmp_path / "nope.excmp", src, _ctx(tmp_path))
    with pytest.raises(ValueError, match="not a folder"):
        engine.compare_folder(arc, tmp_path / "nope", _ctx(tmp_path))
    with pytest.raises(ValueError, match="not a folder"):
        engine.compare_folder(arc, src / "a.txt", _ctx(tmp_path))


def test_a_password_protected_archive_needs_its_password_and_then_compares(tmp_path):
    pytest.importorskip("argon2")
    src = _tree(tmp_path / "photos")
    arc = tmp_path / "locked.excmp"
    engine.compress([src], arc, Profile.FAST, _ctx(tmp_path), password="correct horse")

    with pytest.raises(engine.EncryptedArchiveError):
        engine.compare_folder(arc, src, _ctx(tmp_path))
    ctx = _ctx(tmp_path)
    result = engine.compare_folder(arc, src, ctx, "correct horse")
    assert result.identical and result.same == 4
    assert list(ctx.temp_dir.iterdir()) == [], "the decrypted copy was left behind"


def test_the_summary_is_one_plain_sentence(made, tmp_path):
    src, arc = made
    assert engine.compare_folder(arc, src, _ctx(tmp_path)).summary() == "Identical: all 4 files match."

    (src / "a.txt").write_text("edited", encoding="utf-8")
    (src / "sub" / "c.txt").unlink()
    (src / "n1.txt").write_text("1", encoding="utf-8")
    (src / "n2.txt").write_text("2", encoding="utf-8")
    text = engine.compare_folder(arc, src, _ctx(tmp_path)).summary()
    assert text == "1 file differs, 1 is missing from the folder, 2 are only in the folder."
