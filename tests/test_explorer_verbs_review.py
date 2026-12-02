"""The adversarial review of the Explorer submenu's engine: each test here failed before its fix.

"Extract here" used to unpack straight into the folder the archive is in, after checking that the
archive's top-level names were free there. That check read names from a LISTING, and what landed was
not always what was listed (7-Zip turns ``aux`` into ``_aux`` and extracts with "yes to all"), and a
restore of ours treated the whole folder as its own (zone marks, modification times and the size
budget covered every bystander file). Now every restore from Explorer goes into a private folder
beside the archive first, and only what really landed there is moved into place, with a rename that
never replaces. These tests pin that, without Qt.
"""

from __future__ import annotations

import json
import os
import subprocess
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
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="Windows names and streams")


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


# -- 1. a device name in the archive: the name checked was not the name that landed ----------------

@needs_7z
@windows_only
@pytest.mark.parametrize("entry,victim", [
    ("aux/x.txt", "_aux/x.txt"), ("com1.txt", "_com1.txt"), ("prn.txt", "_prn.txt"),
    ("lpt1/readme.md", "_lpt1/readme.md"), ("com5", "_com5"),
])
def test_a_device_named_entry_never_replaces_the_file_7zip_renames_it_onto(tmp_path, entry, victim):
    """``aux`` does not exist beside the archive, so the old check passed; 7-Zip then wrote ``_aux``
    with "yes to all" over the person's own ``_aux\\x.txt`` and the job said success."""
    dl = tmp_path / "dl"
    mine = dl / victim
    mine.parent.mkdir(parents=True)
    mine.write_text("USER'S OWN FILE")
    archive = _zip(dl / "pack.zip", {entry: "FROM THE ARCHIVE"})
    result = engine.extract_beside(archive, "here", _ctx(tmp_path))
    assert mine.read_text() == "USER'S OWN FILE"
    assert result.out_dir != dl and result.out_dir.parent == dl
    assert [p.read_text() for p in result.out_dir.rglob("*") if p.is_file()] == ["FROM THE ARCHIVE"]


@pytest.mark.parametrize("names", [["aux/x.txt"], ["COM1"], ["nul.txt"], ["LPT1.tar.gz"], ["sub/con"],
                                   ["COM¹"], ["ok.txt", "Prn.log"]])
def test_a_device_name_anywhere_in_an_entry_is_not_a_plain_path(names):
    assert engine._plain_top_names(names) is None


# -- 2. bystanders: only what came out of the archive is marked or stamped --------------------------

@windows_only
def test_extract_here_leaves_every_other_file_in_the_folder_exactly_as_it_was(tmp_path):
    """A downloaded .excmp carries a Zone.Identifier, and the restore copies it onto what it restored.
    It used to copy it onto EVERY file under the destination, which for "Extract here" is the person's
    whole Downloads folder, and writing the stream changed each file's modification time."""
    dl = tmp_path / "dl"
    archive = _ours(tmp_path, dl)
    (dl / "sub").mkdir()
    bystanders = [dl / "my-own-report.txt", dl / "sub" / "deep.txt"]
    old = time.time() - 86400 * 30
    for path in bystanders:
        path.write_text("mine")
        os.utime(path, (old, old))
    try:
        with open(str(archive) + ":Zone.Identifier", "w") as f:
            f.write("[ZoneTransfer]\nZoneId=3\n")
    except OSError:
        pytest.skip("this volume has no alternate data streams")
    before = {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in bystanders}
    result = engine.extract_beside(archive, "here", _ctx(tmp_path))
    assert result.out_dir == dl
    for path in bystanders:
        assert _zone(path) is None, path
        assert (path.stat().st_mtime_ns, path.read_bytes()) == before[path], path
    assert "ZoneId=3" in (_zone(dl / "proj" / "a.txt") or "")      # the restored file IS marked


# -- 3. a folder that already holds a lot is not counted against the archive -------------------------

def test_extract_here_does_not_count_the_folders_other_files_against_the_archive(tmp_path, monkeypatch):
    """The decoded-size guard measured the whole destination. With >64 MiB of other files beside the
    archive the restore was refused ("produced 90 MiB") and a half-restored proj\\ was left behind.
    The 64 MiB floor is lowered here so a 2 MiB bystander stands in for a full Downloads folder."""
    monkeypatch.setattr(engine, "_STAGE_FLOOR_BYTES", 64 << 10)
    dl = tmp_path / "dl"
    archive = _ours(tmp_path, dl, tree={"proj/a.txt": "hello " * 2000})
    (dl / "bystander.bin").write_bytes(b"\0" * (2 << 20))
    result = engine.extract_beside(archive, "here", _ctx(tmp_path))
    assert result.out_dir == dl and result.verified == 1
    assert _names(dl) == ["bystander.bin", "one.excmp", "proj", "proj/a.txt"]


@pytest.mark.skipif(not os.environ.get("EXCMP_BIG_BYSTANDER"), reason="writes 90 MiB; set EXCMP_BIG_BYSTANDER=1")
def test_extract_here_beside_ninety_real_mebibytes(tmp_path):
    dl = tmp_path / "dl"
    archive = _ours(tmp_path, dl, tree={"proj/a.txt": "hello " * 2000})
    with open(dl / "bystander.bin", "wb") as f:
        f.seek(90 << 20)
        f.write(b"\0")
    assert engine.extract_beside(archive, "here", _ctx(tmp_path)).out_dir == dl


# -- 3 and 6. nothing is left behind when a restore fails ----------------------------------------------

@pytest.mark.parametrize("mode", ["here", "folder"])
def test_a_restore_of_ours_that_fails_its_check_leaves_no_file_behind(tmp_path, monkeypatch, mode):
    """Fails AFTER every file was written (the SHA-256 comparison): the worst moment for debris."""
    from excmp.verify import VerifyError
    dl = tmp_path / "dl"
    archive = _ours(tmp_path, dl)
    (dl / "mine.txt").write_text("mine")

    def fail(*a, **k):
        raise VerifyError("a.txt does not match its saved fingerprint")
    monkeypatch.setattr(engine, "verify_restore", fail)
    with pytest.raises(VerifyError):
        engine.extract_beside(archive, mode, _ctx(tmp_path))
    assert _names(dl) == ["mine.txt", "one.excmp"]


@needs_7z
@pytest.mark.parametrize("mode", ["here", "folder"])
def test_an_encrypted_zip_with_no_password_leaves_no_empty_files_among_the_persons_own(tmp_path, mode):
    """7-Zip creates each file before it finds it cannot decrypt it: 0-byte secret1.txt and
    secret2.txt used to stay beside the person's files."""
    seven = find_tools()["7z"].path
    src = tmp_path / "src"
    src.mkdir()
    for name in ("secret1.txt", "secret2.txt"):
        (src / name).write_text("s" * 5000)
    dl = tmp_path / "dl"
    dl.mkdir()
    archive = dl / "locked.zip"
    made = subprocess.run([seven, "a", "-tzip", "-pcorrect", str(archive), str(src / "secret1.txt"),
                           str(src / "secret2.txt")], capture_output=True)
    if made.returncode != 0:
        pytest.skip("this 7-Zip cannot write an encrypted zip")
    (dl / "mine.txt").write_text("mine")
    with pytest.raises(engine.EncryptedArchiveError):
        engine.extract_beside(archive, mode, _ctx(tmp_path))
    assert _names(dl) == ["locked.zip", "mine.txt"]


# -- the private folder itself --------------------------------------------------------------------------

@needs_7z
@pytest.mark.parametrize("mode", ["here", "folder"])
def test_the_restore_runs_in_a_private_folder_beside_the_archive_and_takes_it_away(tmp_path, monkeypatch, mode):
    archive = _zip(tmp_path / "dl" / "bundle.zip", {"a.txt": "one", "sub/b.txt": "two"})
    seen = []
    real = engine._extract_foreign

    def spy(opened, out_dir, *a, **k):
        seen.append(Path(out_dir))
        return real(opened, out_dir, *a, **k)
    monkeypatch.setattr(engine, "_extract_foreign", spy)
    result = engine.extract_beside(archive, mode, _ctx(tmp_path))
    (content,) = seen
    stage = content.parent                                   # ~x-1a2b3c, with the restore made in its "c"
    assert stage.parent == archive.parent and stage.name.startswith("~x-") and content.name == "c"
    assert content != result.out_dir and not stage.exists()
    assert not [p for p in archive.parent.iterdir() if p.name.startswith("~")]


@needs_7z
def test_a_name_that_appears_at_the_last_moment_sends_the_whole_archive_to_a_new_folder(tmp_path, monkeypatch):
    """Between "every name is free" and the move, something else wrote one of the names. The move never
    replaces, the items already moved are taken back, and the archive ends up whole in one new folder."""
    archive = _zip(tmp_path / "dl" / "bundle.zip", {"a.txt": "one", "b.txt": "two", "c.txt": "three"})
    dl = archive.parent
    real, calls = engine._rename_no_replace, []

    def racing(src, dst):
        calls.append(Path(dst).name)
        if len(calls) == 2:
            Path(dst).write_text("SOMEBODY ELSE GOT THERE FIRST")
            raise FileExistsError(dst)
        return real(src, dst)
    monkeypatch.setattr(engine, "_rename_no_replace", racing)
    result = engine.extract_beside(archive, "here", _ctx(tmp_path))
    assert result.out_dir == dl / "bundle"
    assert sorted(p.name for p in result.out_dir.iterdir()) == ["a.txt", "b.txt", "c.txt"]
    raced = dl / calls[1]
    assert raced.read_text() == "SOMEBODY ELSE GOT THERE FIRST"
    assert sorted(p.name for p in dl.iterdir()) == sorted(["bundle", "bundle.zip", calls[1]])


def test_the_move_into_place_refuses_a_name_that_exists(tmp_path):
    src, dst = tmp_path / "from.txt", tmp_path / "to.txt"
    src.write_text("new")
    dst.write_text("old")
    with pytest.raises(FileExistsError):
        engine._rename_no_replace(src, dst)
    assert (src.read_text(), dst.read_text()) == ("new", "old")
    (tmp_path / "dir").mkdir()
    (tmp_path / "taken").mkdir()
    with pytest.raises(FileExistsError):
        engine._rename_no_replace(tmp_path / "dir", tmp_path / "taken")


def test_a_private_folder_that_cannot_be_made_is_said_plainly(tmp_path, monkeypatch):
    archive = tmp_path / "dl" / "a.zip"
    archive.parent.mkdir()
    archive.write_bytes(b"x")

    def refuse(self, *a, **k):
        raise PermissionError(13, "Access is denied")
    monkeypatch.setattr(Path, "mkdir", refuse)
    with pytest.raises(ContainerError) as err:
        engine._claim_private_folder(archive)
    assert "Access is denied" in str(err.value) and "Extract…" in str(err.value)


# -- 7. the count is what is on disk ---------------------------------------------------------------------

@needs_7z
@windows_only
def test_two_entries_that_are_one_file_on_this_disk_are_counted_as_one(tmp_path):
    archive = _zip(tmp_path / "dl" / "odd.zip", {"a.txt": "lower", "A.TXT": "UPPER"})
    result = engine.extract_beside(archive, "here", _ctx(tmp_path))
    on_disk = [p for p in archive.parent.rglob("*") if p.is_file() and p != archive]
    assert result.files_restored == len(on_disk) == 1


# -- 13. an archive with nothing in it leaves no folder --------------------------------------------------

@needs_7z
@pytest.mark.parametrize("mode", ["here", "folder"])
def test_an_empty_archive_leaves_no_empty_folder(tmp_path, mode):
    archive = tmp_path / "dl" / "empty.zip"
    archive.parent.mkdir()
    zipfile.ZipFile(archive, "w").close()
    result = engine.extract_beside(archive, mode, _ctx(tmp_path))
    assert result.files_restored == 0 and result.out_dir == archive.parent
    assert _names(archive.parent) == ["empty.zip"]


# -- 5. a zip that merely contains a manifest.json is not one of ours -------------------------------------

def _extension_zip(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("manifest.json", '{"name": "my extension", "version": "1.0"}')
        z.writestr("background.js", "console.log(1)")
    return path


@needs_7z
def test_a_healthy_zip_with_a_manifest_json_is_tested_and_extracted_by_7zip(tmp_path):
    """A browser extension, a web app, a Minecraft pack: all are zips with a manifest.json."""
    archive = _extension_zip(tmp_path / "dl" / "extension.zip")
    assert not engine.is_excmp(archive) and not engine.is_ours(archive)
    tested = engine.test_any(archive, _ctx(tmp_path))
    assert tested.ok and tested.ledger_backed is False and tested.tested == 2
    result = engine.extract_beside(archive, "here", _ctx(tmp_path))
    assert result.out_dir == archive.parent and result.ledger_backed is False
    assert json.loads((archive.parent / "manifest.json").read_text())["name"] == "my extension"
    folder = engine.extract_beside(archive, "folder", _ctx(tmp_path))
    assert sorted(p.name for p in folder.out_dir.iterdir()) == ["background.js", "manifest.json"]


@pytest.mark.parametrize("manifest", ['{"name": "x"}', "[1, 2]", "not json at all", '"a string"', "{}",
                                      '{"schema": "two", "inputs": {}}'])
def test_what_is_not_our_manifest_does_not_make_a_zip_ours(tmp_path, manifest):
    archive = tmp_path / "thing.zip"
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("manifest.json", manifest)
    assert not engine.is_excmp(archive)


def test_our_archive_under_another_name_is_still_ours(tmp_path):
    """The manifest decides, not the extension: a renamed .excmp keeps its checked restore."""
    archive = _ours(tmp_path, tmp_path / "dl")
    renamed = archive.with_name("backup.zip")
    archive.rename(renamed)
    assert engine.is_excmp(renamed) and engine.is_ours(renamed)
    result = engine.extract_beside(renamed, "folder", _ctx(tmp_path))
    assert result.ledger_backed and result.verified == 1


@pytest.mark.parametrize("name", ["future.excmp", "future.zip"])
def test_an_archive_of_ours_this_build_cannot_read_is_refused_not_handed_to_7zip(tmp_path, name):
    """A manifest from a newer version is still OURS, under any name. Handing it to 7-Zip would unpack
    the container's insides into the person's folder and call it a restore with nothing to check."""
    archive = _ours(tmp_path, tmp_path / "dl")
    future = archive.with_name(name)
    with zipfile.ZipFile(archive) as src, zipfile.ZipFile(future, "w") as dst:
        for info in src.infolist():
            data = src.read(info)
            if info.filename == "manifest.json":
                doc = json.loads(data)
                doc["schema"] = 9999
                data = json.dumps(doc).encode()
            dst.writestr(info, data)
    archive.unlink()
    assert engine.is_excmp(future)
    with pytest.raises(ContainerError) as err:
        engine.extract_beside(future, "folder", _ctx(tmp_path))
    assert "newer version" in str(err.value)
    assert _names(future.parent) == [name]


def test_a_file_named_excmp_with_a_broken_manifest_is_reported_as_ours_and_damaged(tmp_path):
    archive = tmp_path / "dl" / "broken.excmp"
    archive.parent.mkdir()
    with zipfile.ZipFile(archive, "w") as z:
        z.writestr("manifest.json", "{ this is not json")
        z.writestr("payload.bin", "x")
    assert engine.is_excmp(archive)
    with pytest.raises(ContainerError):
        engine.extract_beside(archive, "here", _ctx(tmp_path))
    assert _names(archive.parent) == ["broken.excmp"]


# -- 9. a failed 7-Zip test is a sentence, not 7-Zip's console ---------------------------------------------

@needs_7z
def test_a_failed_test_is_said_in_one_plain_sentence(tmp_path):
    archive = tmp_path / "dl" / "bundle.zip"
    archive.parent.mkdir()
    payload = os.urandom(4096)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_STORED) as z:
        z.writestr("data.bin", payload)
    data = bytearray(archive.read_bytes())
    data[bytes(data).index(payload[:64]) + 1000] ^= 0xFF
    archive.write_bytes(bytes(data))
    with pytest.raises(ContainerError) as err:
        engine.test_any(archive, _ctx(tmp_path))
    said = str(err.value)
    assert "bundle.zip did not pass 7-Zip's test" in said and "damaged" in said
    assert "\n" not in said and "7z.exe" not in said and "7za.exe" not in said and len(said) < 250
    assert str(tmp_path) not in said


# -- the same two faults at their root: a restore into ANY folder that already holds things ---------------
# (The Restore tab lets a person choose such a folder; the private folder above only covers Explorer.)

@windows_only
def test_a_restore_into_a_folder_with_other_files_marks_only_what_it_restored(tmp_path):
    archive = _ours(tmp_path, tmp_path / "dl")
    dest = tmp_path / "existing"
    dest.mkdir()
    mine = dest / "mine.txt"
    mine.write_text("mine")
    old = time.time() - 86400 * 30
    os.utime(mine, (old, old))
    try:
        with open(str(archive) + ":Zone.Identifier", "w") as f:
            f.write("[ZoneTransfer]" + chr(10) + "ZoneId=3" + chr(10))
    except OSError:
        pytest.skip("this volume has no alternate data streams")
    before = mine.stat().st_mtime_ns
    engine.extract(archive, dest, _ctx(tmp_path))
    assert _zone(mine) is None and mine.stat().st_mtime_ns == before
    assert "ZoneId=3" in (_zone(dest / "proj" / "a.txt") or "")


def test_a_restore_into_a_full_folder_is_not_refused_for_what_was_already_there(tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "_STAGE_FLOOR_BYTES", 64 << 10)
    archive = _ours(tmp_path, tmp_path / "dl", tree={"proj/a.txt": "hello " * 2000})
    dest = tmp_path / "existing"
    dest.mkdir()
    (dest / "bystander.bin").write_bytes(bytes(2 << 20))
    result = engine.extract(archive, dest, _ctx(tmp_path))
    assert result.verified == 1 and (dest / "proj" / "a.txt").is_file()


def test_the_size_guard_still_refuses_an_archive_that_produces_far_more_than_it_declares(tmp_path, monkeypatch):
    """Not weakened: what was already in the folder is left out of the sum, what the archive writes is not."""
    archive = _ours(tmp_path, tmp_path / "dl", tree={"proj/a.txt": "hello " * 20000})
    dest = tmp_path / "existing"
    dest.mkdir()
    (dest / "bystander.bin").write_bytes(bytes(1 << 20))
    monkeypatch.setattr(engine, "_STAGE_FLOOR_BYTES", -200_000)       # the budget is now below what it restores
    with pytest.raises(ContainerError) as err:
        engine.extract(archive, dest, _ctx(tmp_path))
    assert "beyond" in str(err.value)
