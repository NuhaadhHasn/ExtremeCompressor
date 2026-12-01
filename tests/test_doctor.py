"""`excmp doctor`: one paste that answers what a bug report always has to ask.

Which version, which Windows, how many cores and how much RAM, how much free space where the work files go, and which helper programs
were found (and whether they came with the app). It was a Python one-liner "to run in the repo", which an installed app's user does not
have. It contains no file names and nothing personal: the home folder is shown as ``~``, and it never prints a user name.
"""

from __future__ import annotations

import getpass
import io
import os
import sys
from contextlib import redirect_stdout
from pathlib import Path

import pytest

from excmp import __version__, doctor
from excmp.tools import find_tools


def test_it_says_which_version_and_how_it_is_running():
    text = doctor.report()
    assert f"ExtremeCompressor {__version__}" in text
    assert "Python" in text and ("installed app" in text or "from source" in text)


def test_it_says_which_windows_and_what_machine():
    text = doctor.report()
    assert "Windows" in text and "cores" in text and "RAM" in text


def test_it_says_how_much_room_the_work_files_have(tmp_path):
    text = doctor.report(temp_dir=tmp_path / "does" / "not" / "exist" / "yet")        # a folder that is not made yet still has a drive
    line = next(ln for ln in text.splitlines() if ln.lower().startswith("free space"))
    assert "GB" in line or "MB" in line
    assert str(tmp_path) not in text                                                    # the drive, never the path


def test_every_tool_the_app_knows_has_a_line():
    text = doctor.report()
    for name in find_tools():
        assert any(ln.startswith(f"  {name}") or ln.startswith(name) for ln in text.splitlines()), name


def test_a_tool_that_came_with_the_app_says_so(monkeypatch):
    from excmp.tools import ToolInfo
    fake = {"precomp": ToolInfo(name="precomp", path=r"C:\app\_internal\tools\bin\precomp\0.4.7\windows\precomp.exe", version="Precomp 0.4.7"),
            "qpdf": None}
    monkeypatch.setattr(doctor, "find_tools", lambda with_versions=False: fake)
    monkeypatch.setattr(doctor, "is_bundled", lambda p: "_internal" in p)
    text = doctor.report()
    assert "precomp" in text and "included with the app" in text
    assert "qpdf" in text and "not found" in text


def test_a_tool_whose_version_cannot_be_read_does_not_break_the_report(monkeypatch):
    from excmp.tools import ToolInfo
    fake = {"flac": ToolInfo(name="flac", path=r"C:\x\flac.exe", version=None)}
    monkeypatch.setattr(doctor, "find_tools", lambda with_versions=False: fake)
    assert "flac" in doctor.report()


def test_nothing_personal_is_in_it(tmp_path):
    text = doctor.report(temp_dir=tmp_path)
    home = str(Path.home())
    assert home not in text and home.lower() not in text.lower()
    assert getpass.getuser().lower() not in text.lower()
    assert "file names" in text.lower() and "personal" in text.lower()                  # and it says so


def test_a_path_under_the_home_folder_is_shown_with_a_tilde(monkeypatch):
    from excmp.tools import ToolInfo
    inside = str(Path.home() / "tools" / "thing.exe")
    monkeypatch.setattr(doctor, "find_tools", lambda with_versions=False: {"thing": ToolInfo(name="thing", path=inside, version="1")})
    text = doctor.report()
    assert "~" in text and inside not in text


def test_the_command_prints_it_and_succeeds():
    from excmp import cli
    out = io.StringIO()
    with redirect_stdout(out):
        code = cli.main(["doctor"])
    assert code == 0 and f"ExtremeCompressor {__version__}" in out.getvalue()


def test_the_bug_report_form_asks_for_it():
    form = (Path(__file__).resolve().parent.parent / ".github" / "ISSUE_TEMPLATE" / "bug_report.yml").read_text(encoding="utf-8")
    assert "excmp doctor" in form and "Copy diagnostics" in form
    assert ".venv" not in form                                                          # the "run this in the repo" one-liner is gone
