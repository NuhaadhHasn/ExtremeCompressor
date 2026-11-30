"""`excmp compare ARCHIVE FOLDER`: the folder comparison from a shell.

The exit code is the answer a script acts on, so it is exact: 0 only when the folder is identical, 3 when it differs,
4 when nothing differs but not everything could be read, and 1 (as for every other command) when the comparison could
not be made at all.
"""

from __future__ import annotations

import json
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from excmp import cli, engine
from excmp.planner import Profile
from excmp.stages.base import StageContext


def _made(tmp_path: Path, files: int = 4) -> tuple[Path, Path]:
    src = tmp_path / "docs"
    (src / "sub").mkdir(parents=True)
    for i in range(files):
        where = src if i % 2 else src / "sub"
        (where / f"f{i:02d}.txt").write_text(f"file number {i} " * 300, encoding="utf-8")
    arc = tmp_path / "docs.excmp"
    engine.compress([src], arc, Profile.FAST, StageContext(temp_dir=tmp_path / "t"))
    return src, arc


def _run(tmp_path, *argv) -> int:
    return cli.main(["compare", *map(str, argv), "--temp", str(tmp_path / "t")])


def test_identical_exits_zero_and_says_so(tmp_path, capsys):
    src, arc = _made(tmp_path)
    code = _run(tmp_path, arc, src)
    out = capsys.readouterr().out
    assert code == 0, out
    assert "Identical: all 4 files match." in out
    assert str(src) in out


def test_differences_exit_three_and_are_listed(tmp_path, capsys):
    src, arc = _made(tmp_path)
    (src / "f01.txt").write_text("edited", encoding="utf-8")
    (src / "sub" / "f00.txt").unlink()
    (src / "new.txt").write_text("new", encoding="utf-8")

    code = _run(tmp_path, arc, src)
    out = capsys.readouterr().out
    assert code == cli.EXIT_DIFFERENT == 3, out
    assert "1 file differs, 1 is missing from the folder, 1 is only in the folder." in out
    assert "docs/f01.txt" in out and "docs/sub/f00.txt" in out and "docs/new.txt" in out
    assert "2 files match" in out


def test_json_is_machine_readable_and_complete(tmp_path, capsys):
    src, arc = _made(tmp_path)
    (src / "f01.txt").write_text("edited", encoding="utf-8")

    code = _run(tmp_path, arc, src, "--json")
    payload = json.loads(capsys.readouterr().out)
    assert code == 3
    assert payload["identical"] is False and payload["complete"] is True
    assert payload["layout"] == "inside"
    # every number the sentence can mention is here, so "complete: false" never arrives with all-zero totals
    assert payload["totals"] == {"in_archive": 4, "same": 3, "changed": 1, "missing": 0, "only_in_folder": 0,
                                 "could_not_be_compared": 0, "empty_folders_missing": 0,
                                 "empty_folders_only_in_folder": 0, "empty_folders_not_compared": 0,
                                 "links_not_compared": 0,
                                 "folders_not_opened": 0, "spelled_differently": 0}
    (entry,) = payload["entries"]
    assert entry["name"] == "docs/f01.txt" and entry["status"] == "changed"
    assert entry["folder_size"] == len("edited") and entry["archive_size"] > entry["folder_size"]
    assert entry["newer"] in ("folder", "")              # edited within seconds of archiving: too close to call
    assert payload["not_listed"] == 0


def test_only_the_first_few_are_listed_and_the_rest_are_counted(tmp_path, capsys):
    src, arc = _made(tmp_path, files=12)
    for p in sorted(src.rglob("*.txt")):
        p.write_text("edited", encoding="utf-8")

    code = _run(tmp_path, arc, src, "--limit", "5")
    out = capsys.readouterr().out
    assert code == 3
    assert out.count("  changed ") == 5, out
    assert "and 7 more" in out

    _run(tmp_path, arc, src, "--limit", "0")
    assert capsys.readouterr().out.count("  changed ") == 12


def test_somebody_elses_archive_is_an_error_not_a_difference(tmp_path, capsys):
    src, _arc = _made(tmp_path)
    foreign = tmp_path / "plain.zip"
    with zipfile.ZipFile(foreign, "w") as zf:
        zf.write(src / "f01.txt", "docs/f01.txt")
    code = _run(tmp_path, foreign, src)
    err = capsys.readouterr().err
    assert code == 1
    assert "error:" in err and "not made by ExtremeCompressor" in err and "Traceback" not in err


def test_a_folder_that_does_not_exist_is_an_error(tmp_path, capsys):
    _src, arc = _made(tmp_path)
    code = _run(tmp_path, arc, tmp_path / "nope")
    assert code == 1
    assert "not a folder" in capsys.readouterr().err


@pytest.mark.skipif(sys.platform != "win32", reason="Windows share-mode locking")
def test_a_file_that_could_not_be_read_exits_four(tmp_path, capsys):
    from tests.test_locked_files import DenyAll

    src, arc = _made(tmp_path)
    with DenyAll(src / "f01.txt"):
        code = _run(tmp_path, arc, src)
    out = capsys.readouterr().out
    assert code == cli.EXIT_INCOMPLETE == 4, out
    assert "1 file could not be compared." in out and "docs/f01.txt" in out and "in use" in out
    assert "Identical" not in out


def test_the_layout_can_be_given(tmp_path, capsys):
    src, arc = _made(tmp_path)
    assert _run(tmp_path, arc, src.parent, "--layout", "parent") == 0
    assert _run(tmp_path, arc, src, "--layout", "inside") == 0
    capsys.readouterr()
    assert _run(tmp_path, arc, src.parent, "--layout", "inside") == 3       # read as the archived folder, it is not


def test_piped_the_way_a_script_runs_it(tmp_path):
    """Through `python -m excmp`, with output captured: the progress frames go to the terminal only as text, the JSON
    stays parseable, and the exit code survives the process boundary."""
    src, arc = _made(tmp_path)
    base = [sys.executable, "-m", "excmp", "compare", str(arc), str(src), "--temp", str(tmp_path / "t")]

    proc = subprocess.run(base, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, proc.stderr
    assert "Identical: all 4 files match." in proc.stdout.replace("\r", "\n").splitlines()

    (src / "f01.txt").write_text("edited", encoding="utf-8")
    proc = subprocess.run(base + ["--json"], capture_output=True, text=True, timeout=120)
    assert proc.returncode == 3, proc.stderr
    assert json.loads(proc.stdout)["totals"]["changed"] == 1


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are a Windows thing")
def test_a_link_added_to_the_folder_is_a_difference_not_identical(tmp_path, capsys):
    """The reviewer's case: two archived files, and a junction added beside them. It used to exit 0."""
    import os

    import _winapi

    src, arc = _made(tmp_path, files=2)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("behind the link", encoding="utf-8")
    _winapi.CreateJunction(str(outside), str(src / "extra"))
    try:
        code = _run(tmp_path, arc, src)
        out = capsys.readouterr().out
        json_code = _run(tmp_path, arc, src, "--json")
        payload = json.loads(capsys.readouterr().out)
    finally:
        os.rmdir(src / "extra")
    assert code == json_code == cli.EXIT_DIFFERENT, out
    assert "Identical" not in out
    assert "1 link in the folder was not compared." in out and "docs/extra" in out
    assert "secret" not in out
    assert payload["identical"] is False and payload["totals"]["links_not_compared"] == 1
    assert [e["status"] for e in payload["entries"]] == ["link"]


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are a Windows thing")
def test_files_archived_through_a_link_exit_four_not_compared(tmp_path, capsys):
    import os

    import _winapi

    src = tmp_path / "docs"
    src.mkdir()
    (src / "a.txt").write_text("alpha " * 300, encoding="utf-8")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "far.txt").write_text("reached through the junction " * 40, encoding="utf-8")
    _winapi.CreateJunction(str(outside), str(src / "through"))
    try:
        arc = tmp_path / "docs.excmp"
        engine.compress([src], arc, Profile.FAST, StageContext(temp_dir=tmp_path / "t"))
        code = _run(tmp_path, arc, src, "--json")
        payload = json.loads(capsys.readouterr().out)
    finally:
        os.rmdir(src / "through")
    assert code == cli.EXIT_INCOMPLETE
    assert payload["complete"] is False and payload["identical"] is False
    assert payload["totals"]["could_not_be_compared"] == 1 and payload["totals"]["links_not_compared"] == 0


def test_the_help_says_what_happens_to_links(capsys):
    with pytest.raises(SystemExit):
        cli.main(["compare", "--help"])
    text = " ".join(capsys.readouterr().out.split())
    assert "never followed" in text and "exit" in text.lower()


def test_a_name_the_console_cannot_print_does_not_turn_a_difference_into_an_error(tmp_path):
    """Found by running it: a file named with the Kelvin sign, on a console in the Western code page. Printing its
    name raised, the command's catch-all printed "error:" and the exit code was 1, "could not compare", for a
    comparison that had finished and found a difference."""
    import os

    src, arc = _made(tmp_path)
    try:
        (src / "\u212a elvin.txt").write_text("new", encoding="utf-8")
    except OSError:
        pytest.skip("this file system cannot hold that name")
    proc = subprocess.run([sys.executable, "-m", "excmp", "compare", str(arc), str(src), "--temp", str(tmp_path / "t")],
                          capture_output=True, timeout=120, env=dict(os.environ, PYTHONIOENCODING="cp1252"))
    out = proc.stdout.decode("cp1252")
    assert proc.returncode == cli.EXIT_DIFFERENT, proc.stderr.decode("cp1252", "replace")
    assert "1 file is only in the folder." in out
    assert "\\u212a elvin.txt" in out, "the name is shown escaped, not dropped"
    assert "nothing was changed" in out, "the report stopped half way"


def test_one_file_matches_is_said_in_good_english(tmp_path, capsys):
    if sys.platform != "win32":
        pytest.skip("capitals are one name only on Windows")
    src, arc = _made(tmp_path)
    (src / "f01.txt").rename(src / "F01.TXT")
    assert _run(tmp_path, arc, src) == 0
    assert "1 file matches but is spelled with different capital letters" in capsys.readouterr().out


def _hash_piped(tmp_path, encoding, *extra):
    import os

    target = tmp_path / "\u212a elvin.txt"
    try:
        target.write_text("kelvin", encoding="utf-8")
    except OSError:
        pytest.skip("this file system cannot hold that name")
    proc = subprocess.run([sys.executable, "-m", "excmp", "hash", str(target), *extra], capture_output=True,
                          timeout=120, env=dict(os.environ, PYTHONIOENCODING=encoding))
    return target, proc


def test_hash_never_prints_a_name_that_is_not_the_files_name(tmp_path):
    """`hash` prints sha256sum layout, which `sha256sum -c` reads back. A name escaped to `\\u212a` is not the
    file's name and the check would not find it: where the console cannot print the name, that is an error, as it
    was before, and never a quietly different name."""
    target, proc = _hash_piped(tmp_path, "cp1252")
    assert proc.returncode == 1, proc.stdout
    assert b"u212a" not in proc.stdout and b"error:" in proc.stderr

    target, proc = _hash_piped(tmp_path, "utf-8")
    assert proc.returncode == 0
    assert proc.stdout.decode("utf-8").strip().endswith(str(target))


def test_json_output_keeps_exact_names_on_any_console(tmp_path):
    target, proc = _hash_piped(tmp_path, "cp1252", "--json")
    assert proc.returncode == 0, proc.stderr
    assert json.loads(proc.stdout.decode("cp1252"))[0]["path"] == str(target)


def test_one_commands_relaxed_console_does_not_leak_into_the_next(tmp_path, monkeypatch):
    """Two commands in one process (a script importing `excmp.cli`). The first may escape names it cannot print;
    that setting was left on the stream, so a `hash` after it printed an escaped name with exit 0."""
    import io

    plain = tmp_path / "plain.txt"
    plain.write_text("text " * 50, encoding="utf-8")
    target = tmp_path / "\u212a elvin.txt"
    try:
        target.write_text("kelvin", encoding="utf-8")
    except OSError:
        pytest.skip("this file system cannot hold that name")
    raw = io.BytesIO()
    console = io.TextIOWrapper(raw, encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", console)

    assert cli.main(["analyze", str(plain), "--json"]) == 0
    assert console.errors == "strict", "the first command left its escaping switched on"
    assert cli.main(["hash", str(target)]) == 1
    console.flush()
    assert b"u212a" not in raw.getvalue()

    assert cli.main(["analyze", str(target)]) == 0           # a human-readable listing still escapes, while it runs
    console.flush()
    assert b"u212a" in raw.getvalue() and console.errors == "strict"
