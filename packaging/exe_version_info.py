"""The Windows version resource for the programs the installer ships (generated, never written by hand).

PyInstaller takes a ``version=`` text file in its own ``VSVersionInfo`` format. Generating it from ``excmp.__version__`` at build
time means the product version of every program is the release's, and cannot be forgotten at a bump.

The strings are the ones the project already uses elsewhere: the company is the installer's ``AppPublisher``, the copyright holder
is the one in ``LICENSE``. Both programs are one product (``ProductName`` is the same), and each says what it is.
"""

from __future__ import annotations

import re
from pathlib import Path

PRODUCT = "ExtremeCompressor"
COMPANY = "NuhaadhHasn"                 # packaging/installer.iss AppPublisher
COPYRIGHT = "Copyright (c) 2026 Nuhaadh Hasan. MIT License"     # LICENSE

#: what each program is, by the name of its file
PROGRAMS = {
    "window": ("ExtremeCompressor.exe", "ExtremeCompressor"),
    "cli": ("excmp.exe", "ExtremeCompressor command line"),
}


def _quad(version: str) -> tuple[int, int, int, int]:
    """``0.1.3`` -> (0, 1, 3, 0); a suffix such as ``rc1`` or ``+local`` is left out of the numbers."""
    numbers = [int(n) for n in re.findall(r"\d+", re.split(r"[+\-]|(?<=\d)(?=[A-Za-z])", version, maxsplit=1)[0])][:4]
    return tuple(numbers + [0] * (4 - len(numbers)))          # type: ignore[return-value]


def render(version: str, filename: str, description: str) -> str:
    """The text of a PyInstaller version file for one program."""
    quad = _quad(version)
    dotted = ".".join(str(n) for n in quad)

    def string(name: str, value: str) -> str:
        return f"StringStruct({name!r}, {value!r})"
    strings = ", ".join([
        string("CompanyName", COMPANY),
        string("FileDescription", description),
        string("FileVersion", dotted),
        string("InternalName", Path(filename).stem),
        string("LegalCopyright", COPYRIGHT),
        string("OriginalFilename", filename),
        string("ProductName", PRODUCT),
        string("ProductVersion", version),
    ])
    return (f"VSVersionInfo(ffi=FixedFileInfo(filevers={quad}, prodvers={quad}, mask=0x3f, flags=0x0, OS=0x40004, "
            f"fileType=0x1, subtype=0x0, date=(0, 0)), "
            f"kids=[StringFileInfo([StringTable('040904B0', [{strings}])]), "
            f"VarFileInfo([VarStruct('Translation', [1033, 1200])])])\n")


def write(version: str, directory: Path) -> dict[str, str]:
    """Write one version file per program into ``directory``; returns ``{"window": path, "cli": path}``."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    made = {}
    for key, (filename, description) in PROGRAMS.items():
        path = directory / f"version-{key}.txt"
        path.write_text(render(version, filename, description), encoding="utf-8")
        made[key] = str(path)
    return made
