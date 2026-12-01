"""The repository's licence is recognisable as MIT, and there is a privacy page that says what the code does.

Found 2026-12-01 while preparing an application for free code signing: GitHub's licence detector reported ``NOASSERTION`` for this
repository, because LICENSE held the standard MIT text FOLLOWED BY a "Note:" block about the external tools (stale, and with a garbled
dash). The detector matches the standard text exactly. The note's substance lives in THIRD-PARTY-NOTICES.md.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

MIT_BODY = """Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE."""


def _licence() -> str:
    return (ROOT / "LICENSE").read_text(encoding="utf-8").replace("\r\n", "\n")


def test_the_licence_file_is_the_standard_mit_text_and_nothing_else():
    text = _licence().strip()
    assert text.startswith("MIT License\n\nCopyright (c) 2026 ")
    assert text.endswith(MIT_BODY), "LICENSE must end with the standard MIT body, with nothing after it"
    assert "Note:" not in text and "---" not in text


def test_the_licence_has_no_garbled_characters():
    assert "�" not in _licence() and not re.search("[Ââ][\u0080-¿€]", _licence())


def test_the_tools_keep_their_own_licences_and_that_is_said_where_it_belongs():
    notices = (ROOT / "THIRD-PARTY-NOTICES.md").read_text(encoding="utf-8")
    assert "keep their own licen" in notices.lower() or "own licence" in notices.lower()


def test_there_is_a_privacy_page_and_the_readme_links_to_it():
    privacy = (ROOT / "PRIVACY.md").read_text(encoding="utf-8")
    assert "no telemetry" in privacy.lower() or "does not collect" in privacy.lower()
    assert "github.com" in privacy
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "PRIVACY.md" in readme


def test_the_privacy_page_names_every_place_the_code_goes_online():
    """Every host the program can contact is named; none is left out (the page would be a lie by omission)."""
    privacy = (ROOT / "PRIVACY.md").read_text(encoding="utf-8")
    hosts = set()
    for sub in ("excmp", "gui"):
        for path in (ROOT / sub).rglob("*.py"):
            hosts |= set(re.findall(r"https?://([a-z0-9.\-]+)/", path.read_text(encoding="utf-8", errors="replace")))
    assert hosts == {"github.com", "api.github.com"}, f"the code names other hosts now: {sorted(hosts)}; say so in PRIVACY.md"
    for host in hosts:
        assert host in privacy, host
