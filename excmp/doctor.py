"""``excmp doctor``: the facts a bug report needs, in one paste.

A bug report used to start with a round of questions: which version, which Windows, how many cores and how much RAM, how much free
space where the work files go, which helper programs were found and whether they came with the app. This answers all of them.

Privacy: it contains no file names and nothing personal. Paths under the home folder are shown with ``~``, drives are named by
letter only, and no user name is printed. It is plain text that a person reads before pasting.
"""

from __future__ import annotations

import os
import platform
import sys
from pathlib import Path

from . import __version__
from .tools import IN_PROCESS, find_tools, is_bundled

_GIB = 1024 ** 3
_MIB = 1024 ** 2


def _tilde(path: str) -> str:
    """The path with the home folder shown as ``~`` (a user name is a name)."""
    home = str(Path.home())
    if home and path.lower().startswith(home.lower()):
        return "~" + path[len(home):]
    return path


def _size(n: int) -> str:
    return f"{n / _GIB:.1f} GB" if n >= _GIB else f"{n / _MIB:.0f} MB"


def _windows() -> str:
    build = ""
    try:
        v = sys.getwindowsversion()                                    # type: ignore[attr-defined]
        build = f" (build {v.build})"
    except AttributeError:
        pass
    return f"{platform.system()} {platform.release()}{build}"


def _free_space(temp_dir: Path | None) -> str:
    """Free space on the drive that holds the work files (the folder need not exist yet: its nearest existing parent is used)."""
    from .engine import _free_bytes
    where = Path(temp_dir) if temp_dir is not None else Path.home() / ".excmp" / "tmp"
    found = _free_bytes(where)
    if found is None:
        return "Free space where work files go: unknown"
    drive = (where.drive or "the drive").rstrip("\\")
    return f"Free space where work files go: {_size(found[0])} (drive {drive})"


def _tool_lines() -> list[str]:
    lines = []
    for name, info in sorted(find_tools(with_versions=True).items()):
        if info is None:
            lines.append(f"  {name:<10} " + ("built in" if name in IN_PROCESS else "not found"))
            continue
        banner = next((ln.strip() for ln in (getattr(info, "version", "") or "").splitlines() if ln.strip()), "version unknown")
        note = "  [included with the app]" if is_bundled(info.path) else ""
        lines.append(f"  {name:<10} {banner}  -  {_tilde(info.path)}{note}")
    return lines


def report(temp_dir: Path | None = None) -> str:
    """The diagnostics text. ``temp_dir`` is where work files go (default: the app's own default)."""
    from .ram import physical_cores, total_ram_bytes
    frozen = bool(getattr(sys, "frozen", False))
    lines = [
        f"ExtremeCompressor {__version__} ({'installed app' if frozen else 'from source'}), Python {platform.python_version()}",
        f"Windows: {_windows()}",
        f"Machine: {physical_cores()} physical cores ({os.cpu_count()} logical), {_size(total_ram_bytes())} RAM",
        _free_space(temp_dir),
        "Helper programs:",
        *_tool_lines(),
        "",
        "This report contains no file names and nothing personal: your home folder is shown as ~ and no user name is printed.",
    ]
    return "\n".join(lines) + "\n"
