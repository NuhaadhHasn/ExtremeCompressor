"""Regenerate the user guide's screenshots (docs/images/guide) from the real app, in one command.

    .venv\\Scripts\\python.exe tools\\guide_shots.py

The guide's pictures used to be copied by hand from a QA sweep and went stale (one still showed "v0.1.0" a release later, others showed
a UI that had since changed). This runs the sweep (`tools/qa_sweep.py`, every surface, offscreen, with the real Windows fonts) into a
temporary folder and copies the DARK-theme render of each surface to the numbered file the guide links to. Nothing here draws or edits
a picture: what is in the guide is what the app drew. The mapping below is the only thing to keep in step with the guide; a test
(`tests/test_guide_shots.py`) fails when a picture the guide links to is neither generated here nor listed as not generated.

README's screenshots and the demo GIF come from `tools/shots.py`, which drives a real compression; this one needs no corpus.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUIDE_IMAGES = ROOT / "docs" / "images" / "guide"

#: guide picture -> the qa_sweep surface it shows (the sweep writes ``dark-<surface>.png`` and ``light-<surface>.png``)
GUIDE_MAP = {
    "01-first-run.png": "00-first-run",
    "02-compress-empty.png": "01-compress-empty",
    "03-compress-populated.png": "05-compress-populated",
    "04-compress-details.png": "06-compress-all-open",
    "05-presets-measured.png": "05b-presets-measured",
    "06-advanced.png": "03-advanced-open",
    "07-extract.png": "07-extract",
    "08-extract-foreign.png": "07e-extract-selection",
    "09-password-prompt.png": "07f-password-prompt",
    "10-settings.png": "07c-settings",
    "11-activity-running.png": "09-activity-running",
    "12-results.png": "10-activity-results",
    "13-failed.png": "12-activity-failed",
    "14-close-banner.png": "11-banner",
    "15-about.png": "04-about",
    "16-compare-differences.png": "07h-compare-differences",
}

#: pictures the guide may link to that this tool does not make (none today; list one here with the reason rather than leaving it stale)
NOT_GENERATED: dict[str, str] = {}


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="excmp-guide-shots-"))
    try:
        run = subprocess.run([sys.executable, str(ROOT / "tools" / "qa_sweep.py"), "--out", str(work)])
        missing = []
        for guide_name, surface in GUIDE_MAP.items():
            source = work / f"dark-{surface}.png"
            if not source.is_file():
                missing.append(f"{guide_name} <- dark-{surface}.png")
                continue
            shutil.copyfile(source, GUIDE_IMAGES / guide_name)
            print(f"{guide_name}  <-  dark-{surface}.png")
        if missing:
            print("NOT MADE (the sweep did not draw these):", *missing, sep="\n  ")
            return 1
        return run.returncode
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
