"""The programs the installer ships carry real version information.

Found 2026-11-30: ``ExtremeCompressor.exe`` and ``excmp.exe`` had NO version resource at all (empty product name, company,
description and version). Windows shows nothing useful for them in Properties or Task Manager, antivirus heuristics treat blank
metadata as a mild red flag, and a code-signing service for open-source projects enforces a product name and a consistent version
on every signed binary. The resource is generated from ``excmp.__version__`` at build time, so it cannot drift from the release.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "packaging"))

import exe_version_info as evi  # noqa: E402
from excmp import __version__   # noqa: E402

versioninfo = pytest.importorskip("PyInstaller.utils.win32.versioninfo")


def _load(text: str):
    """Evaluate the text the way PyInstaller does: with its own classes in scope."""
    ns = {n: getattr(versioninfo, n) for n in ("VSVersionInfo", "FixedFileInfo", "StringFileInfo", "StringTable",
                                                "StringStruct", "VarFileInfo", "VarStruct")}
    return eval(text, ns)                                           # noqa: S307 (our own generated text)


def _strings(info) -> dict[str, str]:
    table = info.kids[0].kids[0]
    return {s.name: s.val for s in table.kids}


def _numbers(ms: int, ls: int) -> tuple[int, int, int, int]:
    """Windows stores a version as two 32-bit halves: (major, minor) and (patch, build)."""
    return (ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF)


def test_the_numbers_come_from_the_release_version():
    info = _load(evi.render("0.1.3", "ExtremeCompressor.exe", "ExtremeCompressor"))
    assert _numbers(info.ffi.fileVersionMS, info.ffi.fileVersionLS) == (0, 1, 3, 0)
    assert _numbers(info.ffi.productVersionMS, info.ffi.productVersionLS) == (0, 1, 3, 0)
    s = _strings(info)
    assert s["FileVersion"] == "0.1.3.0" and s["ProductVersion"] == "0.1.3"


def test_a_pre_release_suffix_never_breaks_the_numeric_part():
    info = _load(evi.render("0.2.0rc1", "excmp.exe", "ExtremeCompressor command line"))
    assert _numbers(info.ffi.fileVersionMS, info.ffi.fileVersionLS) == (0, 2, 0, 0)
    assert _strings(info)["ProductVersion"] == "0.2.0rc1"


def test_the_real_release_version_is_representable():
    info = _load(evi.render(__version__, "ExtremeCompressor.exe", "ExtremeCompressor"))
    assert _strings(info)["ProductVersion"] == __version__


def test_the_names_say_who_and_what():
    window = _strings(_load(evi.render("0.1.3", "ExtremeCompressor.exe", "ExtremeCompressor")))
    cli = _strings(_load(evi.render("0.1.3", "excmp.exe", "ExtremeCompressor command line")))
    for s in (window, cli):
        assert s["ProductName"] == "ExtremeCompressor"            # one product, whichever program it is
        assert s["CompanyName"] == "NuhaadhHasn"                  # the installer's AppPublisher
        assert "MIT" in s["LegalCopyright"] and "Nuhaadh Hasan" in s["LegalCopyright"]   # as in LICENSE
    assert window["OriginalFilename"] == "ExtremeCompressor.exe" and cli["OriginalFilename"] == "excmp.exe"
    assert window["FileDescription"] != cli["FileDescription"]    # the two programs say what each one is


def test_write_makes_one_file_per_program(tmp_path):
    made = evi.write("0.1.3", tmp_path)
    assert set(made) == {"window", "cli"}
    assert all(Path(p).is_file() for p in made.values())
    assert "ExtremeCompressor.exe" in Path(made["window"]).read_text(encoding="utf-8")


def test_the_spec_gives_both_programs_their_version_resource():
    spec = (ROOT / "packaging" / "ExtremeCompressor.spec").read_text(encoding="utf-8")
    assert len(re.findall(r"version=", spec)) >= 2 and "exe_version_info" in spec


def test_the_installer_file_itself_says_who_and_what():
    iss = (ROOT / "packaging" / "installer.iss").read_text(encoding="utf-8")
    for directive in ("VersionInfoCompany=NuhaadhHasn", "VersionInfoProductName=ExtremeCompressor",
                      "VersionInfoDescription=", "VersionInfoCopyright=", "VersionInfoVersion=", "VersionInfoProductVersion="):
        assert directive in iss, directive


def test_the_smoke_test_checks_the_built_programs():
    smoke = (ROOT / "packaging" / "smoke_test.py").read_text(encoding="utf-8")
    assert "ProductName" in smoke and "__version__" in smoke
