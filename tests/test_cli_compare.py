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
    assert payload["totals"] == {"in_archive": 4, "same": 3, "changed": 1, "missing": 0, "only_in_folder": 0,
                                 "could_not_be_read": 0, "empty_folders_missing": 0,
                                 "empty_folders_only_in_folder": 0}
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
    assert "could not be read" in out and "docs/f01.txt" in out and "in use" in out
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
    assert proc.stdout.strip().splitlines()[-1].startswith("Identical") or "Identical" in proc.stdout

    (src / "f01.txt").write_text("edited", encoding="utf-8")
    proc = subprocess.run(base + ["--json"], capture_output=True, text=True, timeout=120)
    assert proc.returncode == 3, proc.stderr
    assert json.loads(proc.stdout)["totals"]["changed"] == 1
