"""The guide's screenshots are made by one command, so they cannot silently go stale.

`tools/guide_shots.py` copies the sweep's render of each surface to the numbered file the guide links to. These tests keep the
mapping honest without drawing anything: every picture the guide links to is generated or explicitly listed as not generated,
and every surface the mapping names is one the sweep really draws.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import guide_shots as gs  # noqa: E402


def _guide_images() -> set[str]:
    text = (ROOT / "docs" / "USER-GUIDE.md").read_text(encoding="utf-8")
    return set(re.findall(r"\]\(images/guide/([^)]+\.png)\)", text))


def test_every_picture_the_guide_links_to_is_generated_or_says_why_not():
    covered = set(gs.GUIDE_MAP) | set(gs.NOT_GENERATED)
    assert _guide_images() <= covered, sorted(_guide_images() - covered)


def test_every_picture_that_is_generated_exists_in_the_guide_folder_and_is_linked():
    assert set(gs.GUIDE_MAP) <= _guide_images(), sorted(set(gs.GUIDE_MAP) - _guide_images())   # no orphan pictures
    for name in gs.GUIDE_MAP:
        assert (gs.GUIDE_IMAGES / name).is_file(), name


def test_every_surface_named_is_one_the_sweep_draws():
    sweep = (ROOT / "tools" / "qa_sweep.py").read_text(encoding="utf-8")
    for guide_name, surface in gs.GUIDE_MAP.items():
        # the sweep names a surface by a string literal, either on its own or as the stem of an f-string
        assert f'"{surface}"' in sweep or f"'{surface}'" in sweep or surface in sweep, (guide_name, surface)


def test_no_two_pictures_show_the_same_surface():
    surfaces = list(gs.GUIDE_MAP.values())
    assert len(surfaces) == len(set(surfaces))
