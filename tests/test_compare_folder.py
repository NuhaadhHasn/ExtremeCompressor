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



class _Spy:
    """A file that records the size of every read, and can do something after the n-th one."""

    def __init__(self, fh, reads, after=None):
        self._fh, self._reads, self._after = fh, reads, after

    def read(self, n=-1):
        data = self._fh.read(n)
        self._reads.append(n)
        if self._after is not None:
            self._after(len(self._reads))
        return data

    def __getattr__(self, name):
        return getattr(self._fh, name)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._fh.close()


def _spy_on_reads(monkeypatch, reads, after=None, how=None):
    """Every file the comparison opens goes through a `_Spy`. ``how`` forces what the open claims about writers."""
    real = compare._open

    def spied(path):
        fh, claimed = real(path) if how is None else (open(path, "rb"), how)
        return _Spy(fh, reads, after), claimed

    monkeypatch.setattr(compare, "_open", spied)


def test_files_are_hashed_in_pieces_never_read_whole(made, tmp_path, monkeypatch):
    src, arc = made
    reads: list[int] = []
    _spy_on_reads(monkeypatch, reads)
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
def test_a_link_added_to_the_folder_is_a_difference_and_is_never_followed(made, tmp_path):
    """A junction put into the folder after archiving. The archiver follows junctions, so archiving this folder again
    would hold what is behind it; calling the folder identical would be false. Nothing behind it is read or listed
    (links are never followed), so the link itself is the difference."""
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
    assert not any("secret" in name for name in seen), "something behind the link was listed"
    assert result.same == 4 and result.extra == 0
    assert result.extra_links == 1 and result.links_skipped == 1
    assert not result.identical, "a folder with a link the archive knows nothing about was called identical"
    assert result.differences == 1 and result.complete
    entry = _by_name(result)["photos/sub/elsewhere"]
    assert entry.status == compare.LINK and "link" in entry.detail
    assert result.summary() == "1 link in the folder was not compared."


@windows_only
def test_a_junction_that_was_there_when_the_folder_was_archived_could_not_be_compared(tmp_path):
    """The other way round: the archiver followed the junction, so the archive holds what was behind it. Those files
    are not followed now, so they are neither missing nor matching: not compared. The link itself is accounted for."""
    import _winapi

    src = _tree(tmp_path / "photos")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "far.txt").write_text("reached through the junction " * 50, encoding="utf-8")
    link = src / "elsewhere"
    _winapi.CreateJunction(str(outside), str(link))
    try:
        arc = tmp_path / "photos.excmp"
        engine.compress([src], arc, Profile.FAST, _ctx(tmp_path))
        assert "photos/elsewhere/far.txt" in {e.name for e in engine.list_archive(arc).entries}
        result = engine.compare_folder(arc, src, _ctx(tmp_path))
    finally:
        os.rmdir(link)
    assert (result.same, result.missing, result.unreadable) == (4, 0, 1)
    assert result.extra_links == 0, "the archive accounts for this link"
    assert "link" in _by_name(result)["photos/elsewhere/far.txt"].detail
    assert not result.complete and not result.identical and result.differences == 0


def _symlink_or_skip(target: Path, link: Path) -> None:
    try:
        os.symlink(target, link)
    except (OSError, NotImplementedError) as exc:
        pytest.skip(f"this account may not create symbolic links here: {exc}")


def test_a_symbolic_link_to_a_file_is_not_read_through(made, tmp_path):
    src, arc = made
    elsewhere = tmp_path / "elsewhere.txt"
    elsewhere.write_text("alpha " * 4000, encoding="utf-8")       # the very bytes the archive holds for a.txt

    _symlink_or_skip(elsewhere, src / "added.txt")
    added = engine.compare_folder(arc, src, _ctx(tmp_path))
    assert added.extra_links == 1 and added.extra == 0 and not added.identical
    assert _by_name(added)["photos/added.txt"].status == compare.LINK
    (src / "added.txt").unlink()

    (src / "a.txt").unlink()
    _symlink_or_skip(elsewhere, src / "a.txt")                    # an archived file swapped for a link to a copy
    swapped = engine.compare_folder(arc, src, _ctx(tmp_path))
    entry = _by_name(swapped)["photos/a.txt"]
    assert entry.status == compare.UNREADABLE and "link" in entry.detail
    assert (swapped.same, swapped.unreadable, swapped.extra_links) == (3, 1, 0)
    assert not swapped.identical and not swapped.complete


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



def test_a_hostile_ledger_name_never_reaches_the_file_system(tmp_path, monkeypatch):
    """Ledger keys come out of the archive. A name is looked up on disk only after it has passed the path validator,
    so `../secret` is simply a file the folder does not have - and nothing outside the folder is even asked about."""
    folder = tmp_path / "proj"
    folder.mkdir()
    secret = tmp_path / "secret.txt"
    secret.write_text("outside the folder", encoding="utf-8")
    digest = hashlib.sha256(secret.read_bytes()).hexdigest()
    ledger = {"proj/../secret.txt": {"size": secret.stat().st_size, "sha256": digest},
              "../secret.txt": {"size": secret.stat().st_size, "sha256": digest}}
    asked: list[str] = []
    for name in ("lstat", "stat"):
        real = getattr(os, name)
        monkeypatch.setattr(compare.os, name,
                            lambda path, *a, _real=real, **k: (asked.append(str(path)), _real(path, *a, **k))[1])
    for layout in (compare.AUTO, compare.PARENT):
        result = compare.compare_ledger(ledger, [], folder, layout=layout)
        # not missing: a name that cannot be a file's name was never looked for, so nothing is claimed about it
        assert result.same == 0 and result.unreadable == 2 and not result.identical
        assert all("not a valid" in e.detail for e in result.entries)
    assert not any("secret" in path for path in asked), asked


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
    monkeypatch.setattr(compare, "_PROGRESS_EVERY_S", 0.0)
    reads: list[int] = []
    _spy_on_reads(monkeypatch, reads)

    def progress(stage, pct):
        if pct > 0:
            ctx.cancel.set()

    ctx.progress_cb = progress
    with pytest.raises(StageError, match="cancelled"):
        engine.compare_folder(arc, src, ctx)
    # a.txt is first and is 24,000 bytes: 24 reads of 1,024. Stopping between files would have made all of them.
    assert 1 <= len(reads) <= 3, f"it read {len(reads)} pieces before stopping: cancel is not checked inside a file"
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


# --------------------------------------------------------------------------------------------------------------------
# review, 2026-11-30: every way it could have said "identical" when it was not
# --------------------------------------------------------------------------------------------------------------------

def _ledger_for(top: str, count: int) -> dict[str, dict]:
    return {f"{top}/f{i:04d}.txt": {"size": len(f"body {i}"), "sha256": hashlib.sha256(f"body {i}".encode()).hexdigest()}
            for i in range(count)}


def test_which_folder_is_never_decided_by_a_sample(tmp_path):
    """1,000 archived files. The folder holds 800 of them directly, all changed, and a stale but complete copy in a
    folder called Top. Looking at every fifth name found only the stale copy, read the folder as "holds Top", and
    called the 800 changed files "not part of the archive": identical. Both readings find files, so it must ask."""
    ledger = _ledger_for("Top", 1000)
    folder = tmp_path / "F"
    (folder / "Top").mkdir(parents=True)
    for i in range(1000):
        (folder / "Top" / f"f{i:04d}.txt").write_bytes(f"body {i}".encode())
        if i % 5:                                       # never one of the names a 200-name sample looked at
            (folder / f"f{i:04d}.txt").write_bytes(b"changed")
    with pytest.raises(compare.AmbiguousFolderError):
        compare.compare_ledger(ledger, [], folder)

    as_parent = compare.compare_ledger(ledger, [], folder, layout=compare.PARENT)      # said outright, it may
    assert as_parent.identical and as_parent.outside == 800


def test_one_archived_name_beside_the_archived_folder_is_enough_to_ask(tmp_path):
    ledger = _ledger_for("Top", 300)
    folder = tmp_path / "F"
    (folder / "Top").mkdir(parents=True)
    for i in range(300):
        (folder / "Top" / f"f{i:04d}.txt").write_bytes(f"body {i}".encode())
    (folder / "f0207.txt").write_bytes(b"changed")
    with pytest.raises(compare.AmbiguousFolderError):
        compare.compare_ledger(ledger, [], folder)


def test_a_folder_holding_a_folder_of_its_own_name_is_not_asked_about_needlessly(tmp_path):
    """`foo/foo/…` is how every Python project looks. The folder that holds a `foo` is still plainly the archived one
    when nothing of the archive is found by reading it the other way."""
    src = tmp_path / "foo"
    (src / "foo").mkdir(parents=True)
    (src / "setup.py").write_text("setup " * 300, encoding="utf-8")
    (src / "foo" / "__init__.py").write_text("init " * 300, encoding="utf-8")
    arc = tmp_path / "foo.excmp"
    engine.compress([src], arc, Profile.FAST, _ctx(tmp_path))
    inside = engine.compare_folder(arc, src, _ctx(tmp_path))
    assert inside.layout == compare.INSIDE and inside.identical
    parent = engine.compare_folder(arc, tmp_path, _ctx(tmp_path))
    assert parent.layout == compare.PARENT and parent.identical


def _slow_file(folder: Path, size: int = 64 * 1024) -> tuple[Path, dict]:
    body = bytes((i * 131 + 17) % 256 for i in range(size))
    target = folder / "big.bin"
    target.write_bytes(body)
    return target, {f"{folder.name}/big.bin": {"size": size, "sha256": hashlib.sha256(body).hexdigest()}}


def test_a_file_rewritten_while_it_is_read_is_not_called_the_same(tmp_path, monkeypatch):
    """Its first byte is rewritten after the first piece has been hashed. The digest then matches the archive, and
    the file on disk does not: it has to be reported as not compared, never as matching."""
    from excmp import sharedread

    folder = tmp_path / "proj"
    folder.mkdir()
    target, ledger = _slow_file(folder)
    monkeypatch.setattr(compare, "_CHUNK", 4096)

    def after(n):
        if n == 2:
            with open(target, "r+b") as writer:
                writer.write(b"\xff")

    _spy_on_reads(monkeypatch, [], after, how=sharedread.PLAIN)       # as where writers cannot be denied
    result = compare.compare_ledger(ledger, [], folder)
    assert result.same == 0, "a file that changed under the read was called the same"
    entry = _by_name(result)["proj/big.bin"]
    assert entry.status == compare.UNREADABLE and "changed while it was being read" in entry.detail
    assert not result.complete and not result.identical and result.differences == 0


@windows_only
def test_nothing_can_write_to_a_file_while_it_is_being_read(tmp_path, monkeypatch):
    """Where Windows allows it the file is opened with writers denied, so the question cannot even arise."""
    folder = tmp_path / "proj"
    folder.mkdir()
    target, ledger = _slow_file(folder)
    monkeypatch.setattr(compare, "_CHUNK", 4096)
    refused: list[bool] = []

    def after(n):
        if n == 2:
            try:
                with open(target, "r+b") as writer:
                    writer.write(b"\xff")
                refused.append(False)
            except PermissionError:
                refused.append(True)

    _spy_on_reads(monkeypatch, [], after)
    result = compare.compare_ledger(ledger, [], folder)
    assert refused == [True], "another program could write to the file in the middle of the read"
    assert result.identical


def test_a_file_somebody_has_open_for_writing_is_read_twice(tmp_path, monkeypatch):
    """Writers cannot be denied when one is already there. Such a file is read twice, and a change between the two
    reads is "changed while it was being read", as it is for the archiver."""
    from excmp import sharedread

    folder = tmp_path / "proj"
    folder.mkdir()
    target, ledger = _slow_file(folder)
    monkeypatch.setattr(compare, "_CHUNK", 16 * 1024)
    reads: list[int] = []

    stamp = target.stat().st_mtime_ns

    def after(n):
        if n == 5:                                      # the first read (4 pieces and the empty one) is over
            with open(target, "r+b") as writer:
                writer.seek(100)
                writer.write(b"\x00\x01")
            os.utime(target, ns=(stamp, stamp))         # a writer that puts the date back: only the bytes tell

    _spy_on_reads(monkeypatch, reads, after, how=sharedread.BUSY)
    real_open = open

    def also_spied(path, mode="r", *a, **k):
        fh = real_open(path, mode, *a, **k)
        return _Spy(fh, reads, None) if mode == "rb" and str(path).endswith("big.bin") else fh

    monkeypatch.setattr(compare, "open", also_spied, raising=False)
    result = compare.compare_ledger(ledger, [], folder)
    assert len(reads) >= 10, "the file was not read a second time"
    assert result.same == 0 and result.unreadable == 1
    assert "changed while it was being read" in result.entries[0].detail


@windows_only
def test_a_name_windows_tells_apart_is_not_folded_into_another(tmp_path):
    """`k.txt` and `\u212a.txt` (the Kelvin sign) are two files to NTFS, and one to `str.lower()`. A folder holding
    only the Kelvin one does not hold the archive's `k.txt`."""
    folder = tmp_path / "Top"
    folder.mkdir()
    body = b"which k is this " * 40
    (folder / "\u212a.txt").write_bytes(body)
    try:
        (folder / "k.txt").write_bytes(body)
        both = {p.name for p in folder.iterdir()} == {"\u212a.txt", "k.txt"}
        (folder / "k.txt").unlink()
    except OSError:
        both = False
    if not both:
        pytest.skip("this file system does not hold k.txt and the Kelvin-sign name as two files")
    ledger = {"Top/k.txt": {"size": len(body), "sha256": hashlib.sha256(body).hexdigest()}}
    result = compare.compare_ledger(ledger, [], folder)
    assert (result.same, result.missing, result.extra) == (0, 1, 1)
    assert not result.identical and result.case_only == 0


@windows_only
def test_a_folder_renamed_only_by_capitals_still_matches_and_what_is_new_in_it_is_found(made, tmp_path):
    """Seen from the folder that holds it: `photos` became `Photos`. Windows says they are one folder, so the files
    match, and a file added inside it is still found (it was not walked at all when names were compared as text)."""
    src, arc = made
    src.rename(tmp_path / "PHOTOS")
    renamed = tmp_path / "PHOTOS"
    result = engine.compare_folder(arc, tmp_path, _ctx(tmp_path), layout=compare.PARENT)
    assert (result.same, result.missing, result.extra) == (4, 0, 0)
    assert any("capital" in note for note in result.notes)

    (renamed / "sub" / "added.txt").write_text("new", encoding="utf-8")
    result = engine.compare_folder(arc, tmp_path, _ctx(tmp_path), layout=compare.PARENT)
    assert (result.same, result.extra) == (4, 1) and not result.identical


@windows_only
def test_a_subfolder_renamed_only_by_capitals_still_matches(made, tmp_path):
    src, arc = made
    (src / "sub").rename(src / "SUB")
    result = engine.compare_folder(arc, src, _ctx(tmp_path))
    assert (result.same, result.missing, result.extra) == (4, 0, 0)
    assert result.case_only == 2


@windows_only
def test_an_empty_folder_renamed_only_by_capitals_is_neither_missing_nor_new(tmp_path):
    src = _tree(tmp_path / "proj")
    (src / "hollow").mkdir()
    arc = tmp_path / "proj.excmp"
    engine.compress([src], arc, Profile.FAST, _ctx(tmp_path))
    (src / "hollow").rename(src / "Hollow")
    result = engine.compare_folder(arc, src, _ctx(tmp_path))
    assert (result.missing_dirs, result.extra_dirs) == (0, 0), result.entries
    assert result.identical


def test_links_are_told_from_the_file_system_not_from_a_python_3_12_method():
    """`os.DirEntry.is_junction` arrived in Python 3.12; on 3.11 every comparison raised AttributeError."""
    import inspect

    assert "is_junction" not in inspect.getsource(compare)


def test_an_archive_that_lists_no_files_is_not_identical_to_anything(tmp_path):
    folder = tmp_path / "proj"
    folder.mkdir()
    with pytest.raises(ValueError, match="lists no files"):
        compare.compare_ledger({}, [], folder)


def test_the_archived_folder_itself_is_never_a_missing_empty_folder(tmp_path):
    folder = tmp_path / "Top"
    folder.mkdir()
    (folder / "a.txt").write_bytes(b"x")
    ledger = {"Top/a.txt": {"size": 1, "sha256": hashlib.sha256(b"x").hexdigest(), "mtime_ns": 1}}
    result = compare.compare_ledger(ledger, ["Top"], folder, layout=compare.INSIDE)
    assert result.missing_dirs == 0 and result.identical


def test_an_archive_from_before_modified_times_and_empty_folders_were_recorded(tmp_path):
    """A pre-K2 ledger: no `mtime_ns`, no list of empty folders. An empty folder in the tree then proves nothing, and
    a changed file cannot be dated."""
    folder = tmp_path / "old"
    (folder / "hollow").mkdir(parents=True)
    (folder / "a.txt").write_bytes(b"as archived")
    (folder / "b.txt").write_bytes(b"edited since")
    ledger = {"old/a.txt": {"size": 11, "sha256": hashlib.sha256(b"as archived").hexdigest()},
              "old/b.txt": {"size": 12, "sha256": hashlib.sha256(b"the original").hexdigest()}}
    result = compare.compare_ledger(ledger, [], folder)
    assert (result.same, result.changed, result.extra_dirs, result.missing_dirs) == (1, 1, 0, 0)
    assert _by_name(result)["old/b.txt"].newer == ""


# -- the copy made to reach a split or protected archive's manifest ---------------------------------------------------

def test_cancel_stops_the_joining_of_an_archive_in_parts(made, tmp_path, monkeypatch):
    from excmp import volumes

    src, arc = made
    digests: dict[str, str] = {}
    parts = volumes.split_file(arc, max(1, arc.stat().st_size // 3), digests)
    volumes.write_parts_sidecar(parts, digests)
    arc.unlink()
    ctx = _ctx(tmp_path)
    monkeypatch.setattr(volumes, "_COPY_CHUNK", 64)
    real_update = hashlib.sha256
    copied = []

    class Counting:
        def __init__(self):
            self._h = real_update()

        def update(self, block):
            copied.append(len(block))
            if len(copied) == 3:
                ctx.cancel.set()                        # the user presses Stop a few blocks into the copy
            self._h.update(block)

        def hexdigest(self):
            return self._h.hexdigest()

    monkeypatch.setattr(volumes.hashlib, "sha256", Counting)
    with pytest.raises(StageError, match="compare: cancelled"):
        engine.compare_folder(parts[0], src, ctx)
    assert len(copied) <= 4, f"the join copied {len(copied)} blocks after it was cancelled"
    assert list(ctx.temp_dir.iterdir()) == [], "the half-joined copy was left behind"


def test_cancel_stops_the_unlocking_of_a_protected_archive(tmp_path, monkeypatch):
    pytest.importorskip("argon2")
    from excmp import crypto

    src = _tree(tmp_path / "photos")
    arc = tmp_path / "locked.excmp"
    engine.compress([src], arc, Profile.FAST, _ctx(tmp_path), password="correct horse")
    ctx = _ctx(tmp_path)
    real_derive = crypto._derive

    def derive(*a, **k):
        ctx.cancel.set()                                # Stop arrives while the key is being worked out
        return real_derive(*a, **k)

    monkeypatch.setattr(crypto, "_derive", derive)
    wrote = []
    real_aesgcm = crypto.AESGCM

    class Watching:
        def __init__(self, key):
            self._real = real_aesgcm(key)

        def decrypt(self, *a, **k):
            wrote.append(1)
            return self._real.decrypt(*a, **k)

    monkeypatch.setattr(crypto, "AESGCM", Watching)
    with pytest.raises(StageError, match="compare: cancelled"):
        engine.compare_folder(arc, src, ctx, "correct horse")
    assert wrote == [], "it went on to decrypt the archive after it was cancelled"
    assert list(ctx.temp_dir.iterdir()) == [], "a decrypted copy was left behind"


def test_a_wrong_password_leaves_nothing_behind(tmp_path):
    pytest.importorskip("argon2")
    src = _tree(tmp_path / "photos")
    arc = tmp_path / "locked.excmp"
    engine.compress([src], arc, Profile.FAST, _ctx(tmp_path), password="correct horse")
    ctx = _ctx(tmp_path)
    with pytest.raises(engine.EncryptedArchiveError):
        engine.compare_folder(arc, src, ctx, "battery staple")
    assert list(ctx.temp_dir.iterdir()) == []


@windows_only
def test_a_big_folder_renamed_only_by_capitals_matches_whatever_its_size(tmp_path, monkeypatch):
    """Files under no archived name used to be held back until the end, up to a limit; past it a matching folder was
    reported as different. Names are now paired as each folder is read: every one of a few hundred is paired while
    its folder is being read (so none is reported first and matched later), and there is no limit left to pass."""
    folder = tmp_path / "t"
    (folder / "data").mkdir(parents=True)
    ledger = {}
    for i in range(300):
        body = f"file {i}".encode()
        (folder / "data" / f"f{i:03d}.txt").write_bytes(body)
        ledger[f"t/DATA/f{i:03d}.txt"] = {"size": len(body), "sha256": hashlib.sha256(body).hexdigest()}
    order: list[str] = []
    walking = [True]
    real_settle = compare._Run.settle

    def settle(self):
        walking[0] = False
        real_settle(self)

    monkeypatch.setattr(compare._Run, "settle", settle)
    result = compare.compare_ledger(ledger, [], folder,
                                    on_entry=lambda e: order.append(e.status if walking[0] else "after the walk"))
    assert (result.same, result.extra, result.missing) == (300, 0, 0)
    assert result.identical and result.case_only == 300
    assert order == [compare.SAME] * 300, "a file was held back and paired only after the whole folder was read"
    limits = [name for name, value in vars(compare).items()
              if isinstance(value, int) and not isinstance(value, bool) and ("HELD" in name or "HOLD" in name)]
    assert limits == [], f"there is a hold-back limit again ({limits}): test it with a small one"


# --------------------------------------------------------------------------------------------------------------------
# second review, 2026-11-30: nothing the archive names may end with no outcome at all
# --------------------------------------------------------------------------------------------------------------------

def _proj_with_empty_folder(tmp_path: Path, *, nested: bool = False) -> tuple[Path, Path, Path]:
    """(the folder, its archive, the empty folder in it). ``nested``: the empty folder is `sub/e`, and `sub` holds
    nothing else."""
    src = tmp_path / "proj"
    hollow = src / "sub" / "e" if nested else src / "cache"
    hollow.mkdir(parents=True)
    (src / "a.txt").write_text("alpha " * 500, encoding="utf-8")
    arc = tmp_path / "proj.excmp"
    engine.compress([src], arc, Profile.FAST, _ctx(tmp_path))
    return src, arc, hollow


def _swap_for_junction(tmp_path: Path, folder: Path) -> Path:
    """Replace the (empty) ``folder`` with a junction to a folder holding three new files."""
    import shutil

    import _winapi

    target = tmp_path / "elsewhere"
    target.mkdir()
    for i in range(3):
        (target / f"new{i}.txt").write_text(f"new {i}", encoding="utf-8")
    shutil.rmtree(folder)
    _winapi.CreateJunction(str(target), str(folder))
    return folder


@windows_only
@pytest.mark.parametrize("layout", [compare.AUTO, compare.PARENT])
def test_an_archived_empty_folder_swapped_for_a_junction_is_a_difference(tmp_path, layout):
    """It said "Identical: the file matches": the empty folder was neither missing nor there, so nothing was said
    about it, and the link counted as one the archive accounts for. Archiving the folder again lists four files."""
    src, arc, hollow = _proj_with_empty_folder(tmp_path)
    link = _swap_for_junction(tmp_path, hollow)
    try:
        folder = src.parent if layout == compare.PARENT else src
        result = engine.compare_folder(arc, folder, _ctx(tmp_path), layout=layout)
    finally:
        os.rmdir(link)
    assert not result.identical
    assert result.same == 1 and result.extra_links == 1 and result.differences == 1
    assert _by_name(result)["proj/cache"].status == compare.LINK
    assert result.folder_outcomes == {"proj/cache": compare.LINK}


@windows_only
def test_an_archived_empty_folder_behind_a_junction_is_not_passed_over(tmp_path):
    """`sub/e` was archived empty; `sub` is now a junction. `e` cannot be looked at, and the archive holds no file
    behind that link, so the link is a difference too."""
    src, arc, _hollow = _proj_with_empty_folder(tmp_path, nested=True)
    link = _swap_for_junction(tmp_path, src / "sub")
    try:
        result = engine.compare_folder(arc, src, _ctx(tmp_path))
    finally:
        os.rmdir(link)
    assert not result.identical and not result.complete
    assert result.unreadable_dirs == 1 and result.extra_links == 1
    entry = _by_name(result)["proj/sub/e/"]
    assert entry.status == compare.UNREADABLE and entry.is_dir and "link" in entry.detail
    assert result.summary() == "1 empty folder could not be compared, 1 link in the folder was not compared."


@windows_only
def test_the_swapped_empty_folder_is_not_identical_from_the_command_line(tmp_path, capsys):
    import json

    from excmp import cli

    src, arc, hollow = _proj_with_empty_folder(tmp_path)
    link = _swap_for_junction(tmp_path, hollow)
    try:
        code = cli.main(["compare", str(arc), str(src), "--json", "--temp", str(tmp_path / "t")])
    finally:
        os.rmdir(link)
    payload = json.loads(capsys.readouterr().out)
    assert code == cli.EXIT_DIFFERENT
    assert payload["identical"] is False and payload["totals"]["links_not_compared"] == 1


def test_an_archived_empty_folder_that_cannot_be_looked_at_could_not_be_compared(tmp_path, monkeypatch):
    folder = tmp_path / "proj"
    (folder / "shut" / "hollow").mkdir(parents=True)
    (folder / "a.txt").write_bytes(b"x")
    ledger = {"proj/a.txt": {"size": 1, "sha256": hashlib.sha256(b"x").hexdigest(), "mtime_ns": 1}}
    real_scandir, real_lstat = os.scandir, os.lstat

    def scandir(path):
        if str(path).endswith("shut"):
            raise PermissionError(13, "Access is denied", str(path))
        return real_scandir(path)

    def lstat(path, *a, **k):
        if str(path).endswith("hollow"):
            raise PermissionError(13, "Access is denied", str(path))
        return real_lstat(path, *a, **k)

    monkeypatch.setattr(compare.os, "scandir", scandir)
    result = compare.compare_ledger(ledger, ["proj/shut/hollow"], folder)       # its folder will not open
    assert result.unreadable_dirs == 1 and result.missing_dirs == 0
    assert not result.complete and not result.identical
    assert result.folder_outcomes == {"proj/shut/hollow": compare.UNREADABLE}

    monkeypatch.setattr(compare.os, "scandir", real_scandir)
    monkeypatch.setattr(compare.os, "lstat", lstat)
    (folder / "shut" / "hollow").rmdir()                 # gone, but asking about it is refused
    result = compare.compare_ledger(ledger, ["proj/shut/hollow"], folder)
    assert result.unreadable_dirs == 1 and not result.identical


@windows_only
def test_every_archived_file_and_empty_folder_ends_with_exactly_one_outcome(tmp_path):
    """The audit: files that match, changed, vanished, sit behind a link or in a folder that is now a link; empty
    folders that are still there, gone, filled, respelled, swapped for a link, or behind one. Each of them is counted
    once, whatever happened to it."""
    import shutil

    import _winapi

    folder = tmp_path / "top"
    for d in ("keep", "gone", "filled", "Respelled", "swapped", "behind/deep", "files/sub", "linked"):
        (folder / d).mkdir(parents=True)
    bodies = {"top/files/same.txt": b"same", "top/files/changed.txt": b"before", "top/files/vanished.txt": b"v",
              "top/files/sub/CASE.txt": b"case", "top/linked/far.txt": b"far"}
    for name, body in bodies.items():
        (tmp_path / name).write_bytes(body)
    ledger = {name: {"size": len(body), "sha256": hashlib.sha256(body).hexdigest(), "mtime_ns": 1}
              for name, body in bodies.items()}
    dirs = ["top/keep", "top/gone", "top/filled", "top/Respelled", "top/swapped", "top/behind/deep"]

    (folder / "files" / "changed.txt").write_bytes(b"after!")
    (folder / "files" / "vanished.txt").unlink()
    (folder / "files" / "sub" / "CASE.txt").rename(folder / "files" / "sub" / "case.TXT")
    (folder / "gone").rmdir()
    (folder / "filled" / "now.txt").write_bytes(b"new")
    (folder / "Respelled").rename(folder / "RESPELLED")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    links = [folder / "swapped", folder / "behind", folder / "linked"]
    for link in links:
        shutil.rmtree(link)
        _winapi.CreateJunction(str(elsewhere), str(link))
    try:
        result = compare.compare_ledger(ledger, dirs, folder)
    finally:
        for link in links:
            os.rmdir(link)

    assert result.same + result.changed + result.missing + result.unreadable == len(ledger)
    assert (result.same, result.changed, result.missing, result.unreadable) == (2, 1, 1, 1)
    assert result.folder_outcomes == {
        "top/keep": compare.SAME, "top/gone": compare.MISSING, "top/filled": compare.SAME,
        "top/Respelled": compare.SAME, "top/swapped": compare.LINK, "top/behind/deep": compare.UNREADABLE}
    assert (result.missing_dirs, result.unreadable_dirs) == (1, 1)
    assert result.extra_links == 2, "swapped and behind: the archive holds no FILE behind either"
    assert result.extra == 1 and not result.identical


def _two_files(tmp_path: Path) -> tuple[Path, dict]:
    folder = tmp_path / "t"
    folder.mkdir()
    (folder / "a.txt").write_bytes(b"a")
    ledger = {"t/a.txt": {"size": 1, "sha256": hashlib.sha256(b"a").hexdigest(), "mtime_ns": 1},
              "t/gone.txt": {"size": 1, "sha256": "0" * 64, "mtime_ns": 1}}
    return folder, ledger


def test_a_result_that_lost_track_of_an_archived_name_is_an_error_not_an_answer(tmp_path, monkeypatch):
    """The last line of defence: if some future branch says nothing about an archived file, the comparison fails
    loudly. It never answers with a file unaccounted for."""
    folder, ledger = _two_files(tmp_path)
    monkeypatch.setattr(compare._Run, "_settle", lambda self, name, meta: None)     # a silent branch
    with pytest.raises(RuntimeError, match="not accounted for"):
        compare.compare_ledger(ledger, [], folder)


def test_the_audit_goes_by_names_not_by_totals(tmp_path, monkeypatch):
    """One file said nothing about and another reported twice add up to the right total. The count is kept per
    archived name: each has exactly one outcome, or there is no answer."""
    folder, ledger = _two_files(tmp_path)
    real_match = compare._Run.match

    def twice(self, name, path, meta, spelled=False):
        real_match(self, name, path, meta, spelled)
        real_match(self, name, path, meta, spelled)

    monkeypatch.setattr(compare._Run, "match", twice)                               # a.txt reported twice ...
    monkeypatch.setattr(compare._Run, "_settle", lambda self, name, meta: None)     # ... gone.txt not at all
    with pytest.raises(RuntimeError, match="twice|not accounted for"):
        compare.compare_ledger(ledger, [], folder)


def test_an_archived_empty_folder_nothing_was_said_about_is_an_error_too(tmp_path, monkeypatch):
    folder, ledger = _two_files(tmp_path)
    monkeypatch.setattr(compare._Run, "_settle_folder", lambda self, name: None)    # a silent branch, for folders
    with pytest.raises(RuntimeError, match="not accounted for"):
        compare.compare_ledger(ledger, ["t/hollow"], folder)

    real = compare._Run._folder_is

    def twice(self, name, outcome, detail=""):
        real(self, name, outcome, detail)
        real(self, name, outcome, detail)

    monkeypatch.undo()
    monkeypatch.setattr(compare._Run, "_folder_is", twice)
    with pytest.raises(RuntimeError, match="twice"):
        compare.compare_ledger(ledger, ["t/hollow"], folder)


def test_a_result_that_does_not_add_up_never_says_identical():
    """`identical` is a claim about every archived file. A result object that does not carry that many matches -
    built by hand, or by a fault - cannot make it."""
    bare = compare.FolderComparison(folder=Path("x"), layout=compare.INSIDE, files_in_archive=5)
    assert not bare.identical and not bare.complete
    assert "Identical" not in bare.summary()

    short = compare.FolderComparison(folder=Path("x"), layout=compare.INSIDE, files_in_archive=5, same=4)
    assert not short.identical and not short.complete

    folders = compare.FolderComparison(folder=Path("x"), layout=compare.INSIDE, files_in_archive=2, same=2,
                                       folder_outcomes={"x/e": compare.MISSING})
    assert not folders.identical, "an archived empty folder that is not there, and no count to say so"

    whole = compare.FolderComparison(folder=Path("x"), layout=compare.INSIDE, files_in_archive=2, same=2,
                                     folder_outcomes={"x/e": compare.SAME})
    assert whole.identical and whole.complete


# -- 8.3 short names: the same file to Windows, and not the same name ------------------------------------------------

def _short_name_or_skip(path: Path) -> str:
    """The 8.3 alias Windows gave ``path``, or skip when this volume makes none."""
    import ctypes

    buf = ctypes.create_unicode_buffer(600)
    got = ctypes.windll.kernel32.GetShortPathNameW(str(path), buf, 600)
    short = Path(buf.value).name if got else path.name
    if short == path.name or not (path.parent / short).exists():
        pytest.skip("this volume does not make 8.3 short names")
    return short


@windows_only
def test_a_short_name_alias_is_not_the_same_name(tmp_path):
    """`LONGFI~1.TXT` opens `LongFileNameHere.txt`, so every lookup agreed they were one file and it was called
    identical "with different capital letters". A restore would make a file called `LONGFI~1.TXT`: not this folder."""
    folder = tmp_path / "top"
    folder.mkdir()
    body = b"the same bytes " * 30
    (folder / "LongFileNameHere.txt").write_bytes(body)
    short = _short_name_or_skip(folder / "LongFileNameHere.txt")
    ledger = {f"top/{short}": {"size": len(body), "sha256": hashlib.sha256(body).hexdigest()}}
    result = compare.compare_ledger(ledger, [], folder)
    assert (result.same, result.missing, result.extra) == (0, 1, 1)
    assert not result.identical and result.case_only == 0


@windows_only
def test_a_short_name_alias_of_a_folder_is_not_the_same_folder(tmp_path):
    folder = tmp_path / "top"
    (folder / "LongDirectoryName").mkdir(parents=True)
    body = b"inside " * 30
    (folder / "LongDirectoryName" / "a.txt").write_bytes(body)
    short = _short_name_or_skip(folder / "LongDirectoryName")
    meta = {"size": len(body), "sha256": hashlib.sha256(body).hexdigest()}
    result = compare.compare_ledger({f"top/{short}/a.txt": meta}, [], folder)
    assert (result.same, result.missing, result.extra) == (0, 1, 1) and not result.identical

    # and seen from the folder that holds it, when the alias is the archived folder's own name
    holder = tmp_path / "holder"
    (holder / "LongDirectoryName").mkdir(parents=True)
    (holder / "LongDirectoryName" / "a.txt").write_bytes(body)
    short = _short_name_or_skip(holder / "LongDirectoryName")
    result = compare.compare_ledger({f"{short}/a.txt": meta}, [], holder, layout=compare.PARENT)
    assert result.same == 0 and result.missing == 1 and not result.identical


@windows_only
def test_two_archived_spellings_of_one_file_are_one_match_and_one_missing(tmp_path):
    """Neither spelling is the folder's own. The first is that file; the second has no file left, which is missing,
    not "in a part of the folder that was not compared"."""
    folder = tmp_path / "proj"
    folder.mkdir()
    body = b"only one of these can exist " * 20
    (folder / "Readme.txt").write_bytes(body)
    meta = {"size": len(body), "sha256": hashlib.sha256(body).hexdigest()}
    result = compare.compare_ledger({"proj/README.TXT": dict(meta), "proj/readme.txt": dict(meta)}, [], folder)
    assert (result.same, result.missing, result.unreadable, result.extra) == (1, 1, 0, 0)
    assert _by_name(result)["proj/readme.txt"].status == compare.MISSING
    assert result.complete and not result.identical


# -- links on a Python without DirEntry.is_junction, and the read where writers cannot be denied -----------------------

@windows_only
def test_a_junction_is_recognised_without_the_python_3_12_method(made, tmp_path, monkeypatch):
    """The source check above pins the word; this one takes the method away. Every directory entry the comparison
    sees raises AttributeError for `is_junction`, as on Python 3.11, and a junction must still be a link."""
    import _winapi

    class Entry311:
        def __init__(self, entry):
            self._entry = entry

        def __getattr__(self, name):
            if name == "is_junction":
                raise AttributeError("'nt.DirEntry' object has no attribute 'is_junction'")
            return getattr(self._entry, name)

    real_scandir = os.scandir

    class Scan311:
        def __init__(self, path):
            self._scan = real_scandir(path)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self._scan.close()

        def __iter__(self):
            return (Entry311(e) for e in self._scan)

    src, arc = made
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("behind the link", encoding="utf-8")
    link = src / "elsewhere"
    _winapi.CreateJunction(str(outside), str(link))
    monkeypatch.setattr(compare.os, "scandir", Scan311)
    try:
        result = engine.compare_folder(arc, src, _ctx(tmp_path))
    finally:
        monkeypatch.setattr(compare.os, "scandir", real_scandir)
        os.rmdir(link)
    assert result.same == 4 and result.extra == 0 and result.extra_links == 1
    assert not result.identical


def test_where_writers_cannot_be_denied_a_writer_that_restores_the_date_is_still_caught(tmp_path, monkeypatch):
    """The plain open (not Windows, or the Win32 call could not be made; never the ordinary path on Windows). The
    date and size come back as they were, so only reading the file a second time can tell."""
    from excmp import sharedread

    folder = tmp_path / "proj"
    folder.mkdir()
    target, ledger = _slow_file(folder)
    monkeypatch.setattr(compare, "_CHUNK", 4096)
    stamp = target.stat().st_mtime_ns

    def after(n):
        if n == 2:
            with open(target, "r+b") as writer:
                writer.write(b"\xff")
            os.utime(target, ns=(stamp, stamp))

    _spy_on_reads(monkeypatch, [], after, how=sharedread.PLAIN)
    result = compare.compare_ledger(ledger, [], folder)
    assert result.same == 0 and result.unreadable == 1, "a rewritten file was called the same"
    assert "changed while it was being read" in result.entries[0].detail


@windows_only
def test_capitals_are_still_paired_on_a_file_system_that_numbers_nothing(made, tmp_path, monkeypatch):
    """exFAT and FAT give files no identity to compare. The real names are asked for instead, and the answers are the
    same: a folder and a file renamed only by capitals match, and a short-name alias still does not."""
    monkeypatch.setattr(compare, "_identity", lambda st: None)
    src, arc = made
    (src / "a.txt").rename(src / "A.TXT")
    src.rename(tmp_path / "PHOTOS")
    result = engine.compare_folder(arc, tmp_path, _ctx(tmp_path), layout=compare.PARENT)
    assert (result.same, result.missing, result.extra) == (4, 0, 0) and result.case_only == 1

    folder = tmp_path / "top"
    folder.mkdir()
    body = b"the same bytes " * 30
    (folder / "LongFileNameHere.txt").write_bytes(body)
    short = _short_name_or_skip(folder / "LongFileNameHere.txt")
    ledger = {f"top/{short}": {"size": len(body), "sha256": hashlib.sha256(body).hexdigest()}}
    assert compare.compare_ledger(ledger, [], folder).same == 0


# --------------------------------------------------------------------------------------------------------------------
# third review, 2026-11-30: the functions called directly, with input no archive of ours would give them
# --------------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("kind", ["set", "generator", "dict", "dict keys", "tuple"])
def test_the_empty_folders_may_come_as_any_iterable(tmp_path, kind):
    """A set of empty folders was dropped on the floor (only a list or tuple was taken), and with it the folder that
    had gone: identical."""
    folder = tmp_path / "proj"
    folder.mkdir()
    (folder / "a.txt").write_bytes(b"a")
    ledger = {"proj/a.txt": {"size": 1, "sha256": hashlib.sha256(b"a").hexdigest(), "mtime_ns": 1}}
    dirs = {"set": {"proj/empty"}, "generator": (d for d in ["proj/empty"]), "dict": {"proj/empty": 1},
            "dict keys": {"proj/empty": 1}.keys(), "tuple": ("proj/empty",)}[kind]
    result = compare.compare_ledger(ledger, dirs, folder)
    assert result.folder_outcomes == {"proj/empty": compare.MISSING}
    assert result.missing_dirs == 1 and not result.identical


@pytest.mark.parametrize("bad", ["proj/empty", b"proj/empty", ["proj/empty", 7], 5])
def test_a_list_of_empty_folders_that_is_not_one_is_refused(tmp_path, bad):
    """A bare string is an iterable of letters, and a number in the list is not a folder. Neither is guessed at."""
    folder = tmp_path / "proj"
    folder.mkdir()
    (folder / "a.txt").write_bytes(b"a")
    ledger = {"proj/a.txt": {"size": 1, "sha256": hashlib.sha256(b"a").hexdigest()}}
    with pytest.raises(ValueError, match="empty folders"):
        compare.compare_ledger(ledger, bad, folder)


@windows_only
@pytest.mark.parametrize("on_disk", ["e", "E"])
def test_one_real_folder_is_not_two_archived_folders(tmp_path, on_disk):
    """An archive from a system where `e` and `E` are two folders: `e` holds x.txt and `E` was empty. A Windows
    folder holds one of them, with x.txt in it. That one is the folder of the file; the empty one is missing."""
    folder = tmp_path / "proj"
    (folder / on_disk).mkdir(parents=True)
    (folder / on_disk / "x.txt").write_bytes(b"x")
    ledger = {"proj/e/x.txt": {"size": 1, "sha256": hashlib.sha256(b"x").hexdigest(), "mtime_ns": 1}}
    result = compare.compare_ledger(ledger, ["proj/E"], folder)
    assert result.same == 1
    assert result.folder_outcomes == {"proj/E": compare.MISSING}
    assert result.missing_dirs == 1 and not result.identical


@windows_only
def test_without_file_identities_a_respelled_folder_that_will_not_open_is_not_compared(tmp_path, monkeypatch):
    """On exFAT/FAT there is no identity to recognise the folder by, and its name here is spelled differently from
    the archive's. The files in it were called missing; they were never looked at."""
    monkeypatch.setattr(compare, "_identity", lambda st: None)
    folder = tmp_path / "proj"
    (folder / "SHUT" / "hollow").mkdir(parents=True)
    body = b"readable " * 50
    (folder / "open.txt").write_bytes(body)
    (folder / "SHUT" / "hidden.txt").write_bytes(body)
    digest = hashlib.sha256(body).hexdigest()
    ledger = {"proj/open.txt": {"size": len(body), "sha256": digest, "mtime_ns": 1},
              "proj/shut/hidden.txt": {"size": len(body), "sha256": digest, "mtime_ns": 1}}
    real = os.scandir

    def scandir(path):
        if str(path).endswith("SHUT"):
            raise PermissionError(13, "Access is denied", str(path))
        return real(path)

    monkeypatch.setattr(compare.os, "scandir", scandir)
    result = compare.compare_ledger(ledger, ["proj/shut/hollow"], folder)
    assert (result.same, result.missing, result.unreadable) == (1, 0, 1)
    assert "could not be opened" in _by_name(result)["proj/shut/hidden.txt"].detail
    assert result.folder_outcomes == {"proj/shut/hollow": compare.UNREADABLE}
    assert not result.complete and not result.identical


@pytest.mark.parametrize("name", ["../a.txt", "C:/a.txt", "proj./a.txt", "proj/a.txt.", "CON/a.txt"])
def test_an_archived_name_that_could_never_be_restored_is_never_the_same(tmp_path, name):
    """Read as the archived folder itself, the first part of every name is dropped, and nobody had checked it: a
    ledger of `../a.txt` matched the folder's a.txt and was identical. A name the restore would refuse is a name
    nothing is claimed about."""
    folder = tmp_path / "proj"
    folder.mkdir()
    (folder / "a.txt").write_bytes(b"a")
    try:
        with open("\\\\?\\" + str(folder / "a.txt."), "wb") as fh:      # a real file by that odd name, where possible
            fh.write(b"a")
    except OSError:
        pass
    ledger = {name: {"size": 1, "sha256": hashlib.sha256(b"a").hexdigest()}}
    try:
        result = compare.compare_ledger(ledger, [], folder, layout=compare.INSIDE)
    finally:
        try:
            os.unlink("\\\\?\\" + str(folder / "a.txt."))
        except OSError:
            pass
    assert result.same == 0 and not result.identical
    assert result.unreadable == 1 and "not a valid" in _by_name(result)[name].detail
    assert not result.complete


def test_an_archived_empty_folder_with_a_name_that_could_never_be_restored(tmp_path):
    folder = tmp_path / "proj"
    folder.mkdir()
    (folder / "a.txt").write_bytes(b"a")
    ledger = {"proj/a.txt": {"size": 1, "sha256": hashlib.sha256(b"a").hexdigest(), "mtime_ns": 1}}
    result = compare.compare_ledger(ledger, ["proj/../elsewhere"], folder)
    assert result.folder_outcomes == {"proj/../elsewhere": compare.UNREADABLE}
    assert not result.identical


@windows_only
def test_without_file_identities_a_look_alike_folder_is_not_the_archived_one(tmp_path, monkeypatch):
    """Where the real names have to be asked for, they have to be able to say no. `k` and the Kelvin-sign folder are
    capitals apart to Python and two folders to Windows: only the first is the archive's `k`. (An answer of "the
    same" to everything would read the second as `k` as well, and report its file as only in the folder.)"""
    monkeypatch.setattr(compare, "_identity", lambda st: None)
    holder = tmp_path / "holder"
    (holder / "k").mkdir(parents=True)
    try:
        (holder / "\u212a").mkdir()
    except OSError:
        pytest.skip("this file system cannot hold that name")
    if len(list(holder.iterdir())) != 2:
        pytest.skip("this file system does not hold k and the Kelvin-sign name as two folders")
    (holder / "k" / "a.txt").write_bytes(b"a")
    (holder / "\u212a" / "a.txt").write_bytes(b"not the archive's")
    ledger = {"k/a.txt": {"size": 1, "sha256": hashlib.sha256(b"a").hexdigest()}}
    result = compare.compare_ledger(ledger, [], holder, layout=compare.PARENT)
    assert (result.same, result.extra, result.outside) == (1, 0, 1)
    assert result.identical
