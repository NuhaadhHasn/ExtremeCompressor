"""What the Explorer submenu's "start at once" entries do, below the window: where "Extract here" and
"Extract to a new folder" may write, and what "Test archive" can honestly claim.

These entries show no destination and ask no question, so the rules are strict and they are tested
here without Qt: nothing that is already there is ever written over, a folder is named from the
archive's own name without ever becoming a path, and an archive that is not ours is tested by
7-Zip and reported as exactly that (it has no SHA-256 ledger).
"""

from __future__ import annotations

import os
import sys
import zipfile
from pathlib import Path

import pytest

from excmp import engine
from excmp.manifest import ContainerError
from excmp.planner import Profile
from excmp.stages.base import StageContext
from excmp.tools import find_tools

needs_7z = pytest.mark.skipif(find_tools().get("7z") is None, reason="7-Zip is not installed here")


def _ctx(tmp_path) -> StageContext:
    return StageContext(temp_dir=tmp_path / "tmp")


def _ours(tmp_path, where: Path, name="one", tree=None) -> Path:
    """A real .excmp of ``proj/a.txt`` (or ``tree``: {relative path: text}), saved in ``where``."""
    src = tmp_path / f"src-{name}"
    tree = tree or {"proj/a.txt": "hello"}
    for rel, text in tree.items():
        target = src / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    where.mkdir(parents=True, exist_ok=True)
    archive = where / f"{name}.excmp"
    engine.compress(sorted(src.iterdir()), archive, Profile("fast"), _ctx(tmp_path))
    return archive


def _zip(path: Path, entries: dict[str, str]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in entries.items():
            z.writestr(name, text)
    return path


def _snapshot(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


# -- the folder's name: one plain name, never a path --------------------------------------------

@pytest.mark.parametrize("archive,folder", [
    ("holiday.zip", "holiday"),
    ("holiday.excmp", "holiday"),
    ("backup.tar.gz", "backup"),
    ("backup.TAR.XZ", "backup"),
    ("backup.tgz", "backup"),
    ("big.excmp.001", "big"),
    ("big.7z.001", "big"),
    ("my files & stuff.zip", "my files & stuff"),           # spaces and an ampersand
    ("100% done (final) [v2].zip", "100% done (final) [v2]"),
    ("Résumé – 履歴書 – отчёт.7z", "Résumé – 履歴書 – отчёт"),   # not ASCII
    ("v1.2.3.zip", "v1.2.3"),                               # only the last extension goes
    ("noextension", "noextension"),
    (".zip", "extracted zip"),                              # nothing left of the name
    ("..zip", "extracted zip"),                             # would be "." : the folder itself
    ("...zip", "extracted zip"),                            # would be "..": its parent
    ("... .zip", "extracted zip"),
    ("CON.zip", "extracted CON.zip"),                       # a device name on Windows
    ("nul.tar.gz", "extracted nul.tar.gz"),
    ("com1.report.zip", "extracted com1.report.zip"),
    ("trailing. .zip", "extracted trailing. .zip"),         # Windows drops a trailing dot or space
])
def test_the_folder_is_named_after_the_archive(archive, folder):
    assert engine.folder_name_for(Path(r"C:\some where") / archive) == folder


@pytest.mark.parametrize("name", [
    "..zip", "...zip", "....", ". . .", "..", ".", "a/../../b.zip", "..\\..\\evil.zip", "C:evil.zip",
    "x:stream.zip", "a\x00b.zip", "tab\there.zip", "new\nline.zip", "que?stion*.zip", "pipe|quote\".zip",
    "<tag>.zip", "CON", "con.zip", "LPT9.tar.gz", "AUX.7z", "  spaced  .zip", "dots....zip",
    "\u202egpj.zip", "x" * 400 + ".zip", "",
])
def test_no_archive_name_can_make_the_folder_name_a_path(name):
    """Whatever a file is called, the answer is ONE usable name: no separator, no drive, not ``.`` or
    ``..``, no trailing dot or space, short enough to take " (99)" and still be a legal name."""
    got = engine.folder_name_for(Path(name) if name else Path("C:/x/"))
    assert got and got not in (".", "..")
    assert not any(c in got for c in '\\/:*?"<>|') and not any(ord(c) < 32 for c in got)
    assert got == got.strip(" .") and len(got) <= 255 - len(" (9999)")
    assert got.split(".")[0].strip().upper() not in engine._DEVICE_NAMES
    assert Path(got).name == got and (Path("C:/base") / got).parent == Path("C:/base")


# -- "Extract to a new folder" ---------------------------------------------------------------------

def test_to_a_new_folder_restores_our_archive_with_every_file_checked(tmp_path):
    archive = _ours(tmp_path, tmp_path / "dl")
    result = engine.extract_beside(archive, "folder", _ctx(tmp_path))
    assert result.out_dir == archive.parent / "one"
    assert (result.out_dir / "proj" / "a.txt").read_text() == "hello"
    assert result.ledger_backed and result.verified == 1 and result.files_restored == 1


def test_to_a_new_folder_never_reuses_a_folder_that_is_there(tmp_path):
    """Not even an empty one, and never a file of that name: " (2)", " (3)"..."""
    archive = _ours(tmp_path, tmp_path / "dl")
    mine = archive.parent / "one" / "proj" / "a.txt"
    mine.parent.mkdir(parents=True)
    mine.write_text("USER EDIT")
    (archive.parent / "one (2)").write_text("a FILE called one (2)")
    (archive.parent / "one (3)").mkdir()
    result = engine.extract_beside(archive, "folder", _ctx(tmp_path))
    assert result.out_dir == archive.parent / "one (4)"
    assert mine.read_text() == "USER EDIT"
    assert (archive.parent / "one (2)").read_text() == "a FILE called one (2)"
    assert list((archive.parent / "one (3)").iterdir()) == []


def test_the_same_archive_twice_gives_two_folders(tmp_path):
    archive = _ours(tmp_path, tmp_path / "dl")
    first = engine.extract_beside(archive, "folder", _ctx(tmp_path))
    second = engine.extract_beside(archive, "folder", _ctx(tmp_path))
    assert (first.out_dir.name, second.out_dir.name) == ("one", "one (2)")


@needs_7z
def test_two_archives_with_the_same_name_do_not_share_a_folder(tmp_path):
    """Select ``a.zip`` and ``a.7z`` (here: ``a.zip`` and ``a.excmp``) and extract both: two folders."""
    ours = _ours(tmp_path, tmp_path / "dl", name="a")
    other = _zip(tmp_path / "dl" / "a.zip", {"readme.txt": "from the zip"})
    one = engine.extract_beside(other, "folder", _ctx(tmp_path))
    two = engine.extract_beside(ours, "folder", _ctx(tmp_path))
    assert one.out_dir != two.out_dir
    assert _snapshot(one.out_dir) == {"readme.txt": b"from the zip"}
    assert _snapshot(two.out_dir) == {"proj/a.txt": b"hello"}


@needs_7z
def test_to_a_new_folder_opens_a_zip_and_says_it_has_no_ledger(tmp_path):
    archive = _zip(tmp_path / "dl" / "photos.zip", {"a.txt": "one", "sub/b.txt": "two"})
    result = engine.extract_beside(archive, "folder", _ctx(tmp_path))
    assert result.out_dir == archive.parent / "photos"
    assert _snapshot(result.out_dir) == {"a.txt": b"one", "sub/b.txt": b"two"}
    assert result.ledger_backed is False and result.verified == 0 and result.files_restored == 2


@needs_7z
@pytest.mark.parametrize("name,folder", [
    ("my files & stuff.zip", "my files & stuff"),
    ("Résumé – 履歴書.zip", "Résumé – 履歴書"),
    ("100% (final) ^caret^ !bang! 'quote'.zip", "100% (final) ^caret^ !bang! 'quote'"),
    ("..zip", "extracted zip"),
])
def test_awkward_archive_names_extract_beside_themselves(tmp_path, name, folder):
    """Spaces, ``&``, ``%``, quotes and non-ASCII reach 7-Zip as one argument, and a name that could
    escape (``..zip``) lands in a folder inside the archive's own."""
    archive = _zip(tmp_path / "dl" / name, {"inside.txt": "payload"})
    before = _snapshot(tmp_path)
    result = engine.extract_beside(archive, "folder", _ctx(tmp_path))
    assert result.out_dir == archive.parent / folder
    assert (result.out_dir / "inside.txt").read_text() == "payload"
    after = _snapshot(tmp_path)
    assert {k: v for k, v in after.items() if not k.startswith(f"dl/{folder}/") and not k.startswith("tmp/")} == before


@needs_7z
def test_a_very_long_path_extracts_or_says_why_in_plain_words(tmp_path):
    deep = tmp_path
    while len(str(deep)) < 235:
        deep = deep / ("d" * 20)
    try:
        deep.mkdir(parents=True)
        archive = _zip(deep / ("a" * 40 + ".zip"), {"inside.txt": "payload"})
    except OSError:
        pytest.skip("this machine cannot make a path that long")
    assert len(str(archive)) > 260
    try:
        result = engine.extract_beside(archive, "folder", _ctx(tmp_path))
    except ContainerError as exc:                           # allowed: a refusal in our own words
        assert "Extract…" in str(exc) or "7-Zip" in str(exc) or "could not" in str(exc)
        assert [p.name for p in deep.iterdir()] == [archive.name]
    except Exception as exc:                                # noqa: BLE001
        from excmp.stages.base import StageError
        assert isinstance(exc, StageError), exc             # 7-Zip's own refusal, reported as a failed job
    else:
        assert result.out_dir.parent == deep
        assert (result.out_dir / "inside.txt").read_text() == "payload"


def test_a_file_that_is_not_an_archive_leaves_no_folder_behind(tmp_path):
    junk = tmp_path / "dl" / "junk.excmp"
    junk.parent.mkdir()
    junk.write_bytes(b"not an archive at all")
    for mode in ("folder", "here"):
        with pytest.raises(Exception):
            engine.extract_beside(junk, mode, _ctx(tmp_path))
        assert [p.name for p in junk.parent.iterdir()] == ["junk.excmp"]


def test_a_folder_that_cannot_be_made_is_said_plainly(tmp_path, monkeypatch):
    archive = tmp_path / "dl" / "a.zip"
    archive.parent.mkdir()
    archive.write_bytes(b"x")

    def refuse(self, *a, **k):
        raise PermissionError(13, "Access is denied")
    monkeypatch.setattr(Path, "mkdir", refuse)
    with pytest.raises(ContainerError) as err:
        engine._claim_new_folder(archive)
    assert "Access is denied" in str(err.value) and "Extract…" in str(err.value)


def test_an_unknown_mode_is_refused(tmp_path):
    with pytest.raises(ValueError):
        engine.extract_beside(tmp_path / "a.zip", "overwrite", _ctx(tmp_path))


# -- "Extract here" -------------------------------------------------------------------------------

def test_here_puts_our_files_beside_the_archive_when_nothing_is_in_the_way(tmp_path):
    archive = _ours(tmp_path, tmp_path / "dl")
    result = engine.extract_beside(archive, "here", _ctx(tmp_path))
    assert result.out_dir == archive.parent
    assert (archive.parent / "proj" / "a.txt").read_text() == "hello"
    assert result.ledger_backed and result.verified == 1


def test_here_puts_several_top_level_things_beside_the_archive(tmp_path):
    archive = _ours(tmp_path, tmp_path / "dl", tree={"one.txt": "1", "two.txt": "2", "sub/three.txt": "3"})
    result = engine.extract_beside(archive, "here", _ctx(tmp_path))
    assert result.out_dir == archive.parent
    got = _snapshot(archive.parent)
    del got[archive.name]
    assert got == {"one.txt": b"1", "two.txt": b"2", "sub/three.txt": b"3"}


def test_here_never_writes_over_a_file_that_is_already_there(tmp_path):
    """The I5 review's finding, kept: one right-click put an edited a.txt back to its archived text."""
    archive = _ours(tmp_path, tmp_path / "dl")
    mine = archive.parent / "proj" / "a.txt"
    mine.parent.mkdir()
    mine.write_text("USER EDIT")
    result = engine.extract_beside(archive, "here", _ctx(tmp_path))
    assert result.out_dir == archive.parent / "one"
    assert mine.read_text() == "USER EDIT"
    assert (result.out_dir / "proj" / "a.txt").read_text() == "hello"


def test_here_treats_a_name_that_differs_only_in_case_as_taken(tmp_path):
    if sys.platform != "win32":
        pytest.skip("names are case-sensitive here")
    archive = _ours(tmp_path, tmp_path / "dl")
    (archive.parent / "PROJ").mkdir()
    (archive.parent / "PROJ" / "A.TXT").write_text("USER EDIT")
    result = engine.extract_beside(archive, "here", _ctx(tmp_path))
    assert result.out_dir == archive.parent / "one"
    assert (archive.parent / "PROJ" / "A.TXT").read_text() == "USER EDIT"


def test_the_second_of_two_archives_with_the_same_contents_does_not_overwrite_the_first(tmp_path):
    """Two archives selected together run one after the other; the second sees what the first made."""
    first = _ours(tmp_path, tmp_path / "dl", name="first", tree={"proj/a.txt": "from the first"})
    second = _ours(tmp_path, tmp_path / "dl", name="second", tree={"proj/a.txt": "from the second"})
    one = engine.extract_beside(first, "here", _ctx(tmp_path))
    two = engine.extract_beside(second, "here", _ctx(tmp_path))
    assert one.out_dir == first.parent and two.out_dir == first.parent / "second"
    assert (first.parent / "proj" / "a.txt").read_text() == "from the first"
    assert (two.out_dir / "proj" / "a.txt").read_text() == "from the second"


@needs_7z
def test_here_unpacks_a_zip_beside_itself_and_counts_only_its_own_files(tmp_path):
    """The count is what this archive put there, not every file in the person's Downloads folder."""
    archive = _zip(tmp_path / "dl" / "bundle.zip", {"readme.txt": "r", "src/main.py": "m", "src/util.py": "u"})
    for n in range(7):
        (archive.parent / f"unrelated-{n}.txt").write_text("mine")
    (archive.parent / "other").mkdir()
    (archive.parent / "other" / "deep.txt").write_text("mine too")
    result = engine.extract_beside(archive, "here", _ctx(tmp_path))
    assert result.out_dir == archive.parent
    assert (archive.parent / "src" / "main.py").read_text() == "m"
    assert result.files_restored == 3 and result.ledger_backed is False


@needs_7z
def test_here_never_lets_a_zip_write_over_a_file(tmp_path):
    archive = _zip(tmp_path / "dl" / "bundle.zip", {"notes.txt": "ARCHIVED", "extra.txt": "new"})
    (archive.parent / "notes.txt").write_text("USER EDIT")
    result = engine.extract_beside(archive, "here", _ctx(tmp_path))
    assert result.out_dir == archive.parent / "bundle"
    assert (archive.parent / "notes.txt").read_text() == "USER EDIT"
    assert not (archive.parent / "extra.txt").exists()      # all of it went to the new folder
    assert (result.out_dir / "notes.txt").read_text() == "ARCHIVED"


@needs_7z
@pytest.mark.parametrize("hostile", ["../escaped.txt", "sub/../../escaped.txt", "/rooted.txt", "a/./b.txt"])
def test_a_zip_whose_entries_are_not_plain_paths_is_never_unpacked_into_a_shared_folder(tmp_path, hostile):
    """An entry that climbs out (``..``) or is rooted: "here" does not trust its own reading of where
    that lands, so the whole archive goes into a new folder, and nothing appears above it."""
    archive = _zip(tmp_path / "top" / "dl" / "evil.zip", {"ok.txt": "fine", hostile: "ESCAPED"})
    result = engine.extract_beside(archive, "here", _ctx(tmp_path))
    assert result.out_dir == archive.parent / "evil"
    assert [p.name for p in archive.parent.iterdir() if p.name != "evil"] == ["evil.zip"]
    outside = [p for p in (tmp_path / "top").rglob("*") if p.is_file()
               and archive.parent / "evil" not in p.parents and p != archive]
    assert outside == []
    assert not (tmp_path / "escaped.txt").exists() and not (tmp_path / "rooted.txt").exists()


@pytest.mark.parametrize("names,tops", [
    (["a.txt", "dir/b.txt", "dir\\c.txt", "dir/"], {"a.txt", "dir"}),
    (["../x"], None), (["a/../x"], None), (["/x"], None), (["a//x"], None), (["./x"], None),
    (["C:/x"], None), (["a.txt:stream"], None), (["trailing./x"], None), (["trailing /x"], None),
    ([" leading/x"], None), (["a\x01b"], None), (["ok.txt", ".."], None), ([], None),
])
def test_which_entry_names_count_as_plain(names, tops):
    assert engine._plain_top_names(names) == tops


# -- "Test archive" -------------------------------------------------------------------------------

def test_testing_our_archive_is_the_checked_verify(tmp_path):
    archive = _ours(tmp_path, tmp_path / "dl")
    before = sorted(p.name for p in archive.parent.iterdir())
    result = engine.test_any(archive, _ctx(tmp_path))
    assert result.ok and result.ledger_backed and result.verified == 1
    assert sorted(p.name for p in archive.parent.iterdir()) == before       # nothing restored beside it


def test_a_damaged_archive_of_ours_does_not_pass(tmp_path):
    archive = _ours(tmp_path, tmp_path / "dl")
    data = bytearray(archive.read_bytes())
    for i in range(len(data) // 3, len(data) // 3 + 64):
        data[i] ^= 0xFF
    archive.write_bytes(bytes(data))
    with pytest.raises(Exception):
        engine.test_any(archive, _ctx(tmp_path))


@needs_7z
def test_testing_a_zip_is_7zips_test_and_says_there_is_no_ledger(tmp_path):
    archive = _zip(tmp_path / "dl" / "bundle.zip", {"a.txt": "one", "sub/b.txt": "two"})
    before = _snapshot(archive.parent)
    result = engine.test_any(archive, _ctx(tmp_path))
    assert result.ok and result.ledger_backed is False
    assert result.verified == 0 and result.tested == 2
    assert _snapshot(archive.parent) == before                              # a test restores nothing


@needs_7z
def test_a_damaged_zip_does_not_pass(tmp_path):
    """A stored (uncompressed) entry with bytes flipped: only the CRC can tell, and 7-Zip's test reads it."""
    archive = tmp_path / "dl" / "bundle.zip"
    archive.parent.mkdir()
    payload = os.urandom(4096)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as z:
        z.writestr("data.bin", payload)
    data = bytearray(archive.read_bytes())
    at = bytes(data).index(payload[:64]) + 1000
    data[at] ^= 0xFF
    archive.write_bytes(bytes(data))
    with pytest.raises(ContainerError) as err:
        engine.test_any(archive, _ctx(tmp_path))
    assert "did not pass" in str(err.value)


@needs_7z
def test_a_file_that_is_not_an_archive_does_not_pass(tmp_path):
    fake = tmp_path / "notes.zip"
    fake.write_text("just some text, renamed")
    with pytest.raises(ContainerError):
        engine.test_any(fake, _ctx(tmp_path))


@needs_7z
def test_an_encrypted_zip_asks_for_the_password_not_reports_damage(tmp_path):
    seven = find_tools()["7z"].path
    import subprocess
    src = tmp_path / "secret.txt"
    src.write_text("secret")
    archive = tmp_path / "dl" / "locked.7z"
    archive.parent.mkdir()
    made = subprocess.run([seven, "a", "-pcorrect horse", str(archive), str(src)], capture_output=True)
    if made.returncode != 0:
        pytest.skip("this 7-Zip cannot write an encrypted archive")
    with pytest.raises(engine.EncryptedArchiveError):
        engine.test_any(archive, _ctx(tmp_path))
    assert engine.test_any(archive, _ctx(tmp_path), "correct horse").tested == 1


@pytest.mark.parametrize("kind", ["plain", "locked"])
def test_is_ours_knows_our_archive_in_each_shape(tmp_path, kind):
    archive = _ours(tmp_path, tmp_path / "dl")
    if kind == "locked":
        from excmp.crypto import encrypt_file
        locked = archive.with_name("locked.excmp")
        encrypt_file(archive, locked, "pw")
        archive = locked
    assert engine.is_ours(archive)


def test_is_ours_is_not_fooled_by_the_extension(tmp_path):
    fake = _zip(tmp_path / "renamed.excmp", {"a.txt": "x"})
    assert not engine.is_ours(fake)
    assert not engine.is_ours(tmp_path / "missing.excmp")
    assert not engine.is_ours(tmp_path)
