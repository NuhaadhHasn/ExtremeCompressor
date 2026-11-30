"""Compare a folder with an archive's ledger: is the folder still exactly what the archive holds?

The ledger in every ``.excmp`` records each file's size and SHA-256 (and, since K2, its modified time and the folders
that were empty). That is everything a comparison needs, so the archive's data is never unpacked: only the folder is
read, each file once, in pieces.

**Only names found by walking the folder are ever opened.** A ledger key comes out of the archive and is never joined
onto a path to read, so a hostile ``../x`` is simply a file the folder does not have. Walking also settles what
looking names up cannot: on Windows ``Readme.txt`` and ``README.TXT`` in a ledger would both be "found" in the one file
a folder can hold, and one of them is in truth missing.

**Links are not followed.** A junction or symbolic link inside the folder leads somewhere that is not the folder;
nothing behind it is listed or read, and archived files that now sit behind one are reported as not compared, never
as missing and never as matching.

**Nothing is written.** Not a byte, not a timestamp.
"""

from __future__ import annotations

import hashlib
import os
import sys
import time
from dataclasses import dataclass, field
from itertools import islice
from pathlib import Path
from typing import Callable, Iterable

from .safepath import UnsafePathError, safe_relpath
from .stages.base import StageError
from .verify import validate_ledger_entries

SAME = "same"
CHANGED = "changed"
MISSING = "missing"
EXTRA = "extra"
UNREADABLE = "unreadable"

#: How the folder relates to what was archived. A ledger key is ``<input name>/<path inside it>``, so the folder is
#: either the archived input itself (``INSIDE``: the first part of every key is dropped) or the folder that holds the
#: archived input or inputs (``PARENT``: keys are used whole). ``AUTO`` works it out and refuses when it cannot.
AUTO = "auto"
INSIDE = "inside"
PARENT = "parent"

#: Which copy of a changed file is newer, by the modified time the manifest recorded.
NEWER_FOLDER = "folder"
NEWER_ARCHIVE = "archive"
#: Same modified time, different content: the file changed without its date changing.
NEWER_NEITHER = "same"

#: Differences kept in the result. The totals are always exact; past this many, the rest are counted, not stored.
MAX_LISTED = 10_000

_CHUNK = 1 << 20
#: Seconds between progress reports.
_PROGRESS_EVERY_S = 0.1
#: FAT stores modified times to 2 seconds, so a copy restored onto it can be that far from the recorded time: a gap
#: this small names neither side as newer. Only an exact match is called "the same date".
_MTIME_SLACK_NS = 2 * 10**9
#: How many of the archive's names are looked for under each reading of the folder, to tell which one it is.
_PROBES = 200

#: Windows treats names that differ only by capitals as one file.
_FOLD = sys.platform == "win32"


class AmbiguousFolderError(ValueError):
    """Both readings of the folder find some of the archive's files, so neither is chosen silently. ``folder`` is the
    folder given and ``top`` the name of the archived folder, for a surface that wants its own words."""

    def __init__(self, folder: Path, top: str):
        self.folder, self.top = Path(folder), top
        super().__init__(
            f"cannot tell which folder was archived: \"{folder}\" holds files from this archive directly, and so "
            f"does the \"{top}\" folder inside it. Say which: --layout inside if this folder is the one that was "
            f"archived, --layout parent if the \"{top}\" folder inside it is")


@dataclass(frozen=True, slots=True)
class CompareEntry:
    """One file (or empty folder) and how the two sides agree about it.

    ``name`` is the name in the archive; for something only in the folder, the name it would have had there. A folder
    ends with ``/``.
    """

    name: str
    status: str
    archive_size: int | None = None
    folder_size: int | None = None
    #: For a changed file whose archive recorded a modified time: ``NEWER_FOLDER``, ``NEWER_ARCHIVE`` or
    #: ``NEWER_NEITHER``. Empty when it is not known.
    newer: str = ""
    #: Plain words: why it could not be read, or what kind of change it is.
    detail: str = ""
    is_dir: bool = False


@dataclass
class FolderComparison:
    folder: Path
    #: ``INSIDE`` or ``PARENT``: how the folder was read.
    layout: str
    files_in_archive: int
    archive: Path | None = None
    same: int = 0
    changed: int = 0
    missing: int = 0
    extra: int = 0
    #: Files that could not be opened or read, or that sit behind a link. Never counted as changed.
    unreadable: int = 0
    #: Empty folders the archive records that the folder lacks, and empty folders only the folder has.
    missing_dirs: int = 0
    extra_dirs: int = 0
    #: Files that match but are spelled with different capital letters in the folder (counted in ``same``).
    case_only: int = 0
    #: The differences, in the order found, at most ``MAX_LISTED`` of them. Matching files are counted, not listed.
    entries: list[CompareEntry] = field(default_factory=list)
    #: Differences beyond the ones in ``entries``.
    not_listed: int = 0
    #: ``PARENT`` only: other things in the folder that the archive does not cover. Counted, not walked.
    outside: int = 0
    links_skipped: int = 0
    folders_unreadable: int = 0
    bytes_read: int = 0
    elapsed_s: float = 0.0
    notes: list[str] = field(default_factory=list)

    @property
    def differences(self) -> int:
        return self.changed + self.missing + self.extra + self.missing_dirs + self.extra_dirs

    @property
    def complete(self) -> bool:
        """Every file of the archive and of the folder was really compared."""
        return not (self.unreadable or self.folders_unreadable)

    @property
    def identical(self) -> bool:
        return self.complete and self.differences == 0

    def summary(self) -> str:
        """The answer in one sentence."""
        if self.identical:
            n = self.files_in_archive
            return "Identical: the file matches." if n == 1 else f"Identical: all {n:,} files match."
        parts: list[str] = []

        def say(count: int, one: str, many: str) -> None:
            if not count:
                return
            noun = ("file " if count == 1 else "files ") if not parts else ""
            parts.append(f"{count:,} {noun}{one if count == 1 else many}")

        say(self.changed, "differs", "differ")
        say(self.missing, "is missing from the folder", "are missing from the folder")
        say(self.extra, "is only in the folder", "are only in the folder")
        say(self.unreadable, "could not be read", "could not be read")
        if self.missing_dirs:
            parts.append(f"{self.missing_dirs:,} empty folder{'' if self.missing_dirs == 1 else 's'} "
                         f"{'is' if self.missing_dirs == 1 else 'are'} missing from the folder")
        if self.extra_dirs:
            parts.append(f"{self.extra_dirs:,} empty folder{'' if self.extra_dirs == 1 else 's'} "
                         f"{'is' if self.extra_dirs == 1 else 'are'} only in the folder")
        if self.folders_unreadable and not parts:
            parts.append(f"{self.folders_unreadable:,} folder{'' if self.folders_unreadable == 1 else 's'} "
                         f"could not be opened")
        return ", ".join(parts) + "."


def extended_path(path: os.PathLike | str) -> str:
    """``path`` in the form Windows accepts past 260 characters. Unchanged elsewhere."""
    text = os.path.abspath(os.fspath(path))
    if sys.platform != "win32" or text.startswith("\\\\?\\"):
        return text
    if text.startswith("\\\\"):
        return "\\\\?\\UNC\\" + text[2:]
    return "\\\\?\\" + text


def _fold(name: str) -> str:
    return name.lower() if _FOLD else name


def _why_unreadable(exc: OSError) -> str:
    if isinstance(exc, PermissionError):
        return "in use by another program (or not readable)"
    return f"could not be read ({exc.strerror or exc})"


def _tops(ledger: dict[str, dict], dirs: Iterable[str]) -> dict[str, bool]:
    """The first part of every archived name, and whether it is a folder (something lives under it)."""
    tops: dict[str, bool] = {}
    for name in ledger:
        head, sep, _rest = name.partition("/")
        tops[head] = tops.get(head, False) or bool(sep)
    for name in dirs:                                    # an empty folder is always inside an archived folder
        tops[name.partition("/")[0]] = True
    return tops


def resolve_layout(ledger: dict[str, dict], dirs: list[str], folder: os.PathLike | str,
                   layout: str = AUTO) -> str:
    """``INSIDE`` or ``PARENT`` for this folder. See the constants.

    The name of the folder is not evidence (a restored copy gets renamed); what is in it is. A sample of the archive's
    names is looked for under each reading. Files under one reading only: that one. Under neither: whichever the
    folder's own shape allows. Under both: :class:`AmbiguousFolderError`.
    """
    if layout not in (AUTO, INSIDE, PARENT):
        raise ValueError(f"layout must be auto, inside or parent, not {layout!r}")
    tops = _tops(ledger, dirs)
    only = next(iter(tops)) if len(tops) == 1 else None
    can_be_inside = only is not None and tops[only]
    if layout == INSIDE and not can_be_inside:
        if only is not None:
            raise ValueError(f"this archive holds the single file \"{only}\", so the folder to compare is the one "
                             f"that holds that file")
        shown = ", ".join(sorted(tops)[:4]) + ("…" if len(tops) > 4 else "")
        raise ValueError(f"this archive holds several things at its top ({shown}), so the folder to compare is the "
                         f"one that holds them")
    if layout != AUTO:
        return layout
    if not can_be_inside:
        return PARENT

    root = extended_path(folder)
    as_parent = as_inside = 0
    step = max(1, len(ledger) // _PROBES)
    for name in islice(ledger, 0, None, step):
        try:
            parts = safe_relpath(name).parts
        except UnsafePathError:
            continue
        as_parent += os.path.lexists(os.path.join(root, *parts))
        if len(parts) > 1:
            as_inside += os.path.lexists(os.path.join(root, *parts[1:]))
    if as_parent and as_inside:
        raise AmbiguousFolderError(Path(folder), only)
    if as_parent or as_inside:
        return PARENT if as_parent else INSIDE
    return PARENT if os.path.isdir(os.path.join(root, only)) else INSIDE


class _Run:
    """One comparison. State lives here so the walk, the hashing and the leftovers share it without ten arguments."""

    def __init__(self, ledger, dirs, folder, layout, cancel, pause, on_entry, on_progress, max_listed):
        self.ledger = ledger
        self.cancel, self.pause = cancel, pause
        self.on_entry, self.on_progress = on_entry, on_progress
        self.max_listed = max_listed
        self.result = FolderComparison(folder=Path(folder), layout=layout, files_in_archive=len(ledger))
        self.pending = set(ledger)                       # archived names not met in the folder yet
        self.dirs = set(dirs)
        self.pending_dirs = set(dirs)
        # An archive made before K2 records neither modified times nor empty folders: an empty folder in the tree
        # then says nothing about a difference.
        first = next(iter(ledger.values()), {})
        self.knows_dirs = bool(dirs) or "mtime_ns" in first
        tops = _tops(ledger, dirs)
        self.top_names = set(tops)
        self.prefix = next(iter(tops)) + "/" if layout == INSIDE else ""
        self.scope = None if layout == INSIDE else {_fold(t) for t in tops}
        self.total_bytes = sum(meta["size"] for meta in ledger.values())
        self.bytes_done = 0
        self.files_done = 0
        self._last_tick = 0.0
        self._folded: dict[str, list[str]] | None = None
        self._case: dict[str, list[tuple[str, str]]] = {}    # folded name -> (name in the folder, path), 2 at most
        self._case_crowded = 0
        self._links: set[str] = set()                        # folded names of links met, as archive names
        self._blocked: set[str] = set()                      # and of folders that could not be opened

    # -- plumbing ----------------------------------------------------------------------------------------------------
    def check(self) -> None:
        while self.pause is not None and self.pause.is_set() and not (self.cancel and self.cancel.is_set()):
            time.sleep(0.1)
        if self.cancel is not None and self.cancel.is_set():
            raise StageError("compare: cancelled")

    def tick(self, final: bool = False) -> None:
        now = time.monotonic()
        if not final and now - self._last_tick < _PROGRESS_EVERY_S:
            return
        self._last_tick = now
        if self.on_progress is not None:
            total = len(self.ledger)
            self.on_progress(total if final else min(self.files_done, total), total,
                             self.bytes_done, self.total_bytes)

    def emit(self, entry: CompareEntry) -> None:
        r = self.result
        if entry.status == SAME:
            r.same += 1
        else:
            if entry.is_dir:
                if entry.status == MISSING:
                    r.missing_dirs += 1
                else:
                    r.extra_dirs += 1
            elif entry.status == CHANGED:
                r.changed += 1
            elif entry.status == MISSING:
                r.missing += 1
            elif entry.status == EXTRA:
                r.extra += 1
            else:
                r.unreadable += 1
            if len(r.entries) < self.max_listed:
                r.entries.append(entry)
            else:
                r.not_listed += 1
        if self.on_entry is not None:
            self.on_entry(entry)

    # -- the walk ----------------------------------------------------------------------------------------------------
    def walk(self, root: str) -> None:
        stack: list[tuple[str, str]] = [("", root)]
        while stack:
            rel, path = stack.pop()
            self.check()
            name = self.prefix + rel if rel else self.prefix.rstrip("/")
            try:
                with os.scandir(path) as scan:
                    entries = sorted(scan, key=lambda e: e.name)
            except OSError as exc:
                if not rel:
                    raise ValueError(f"{self.result.folder} could not be opened: "
                                     f"{_why_unreadable(exc)}") from exc
                self.result.folders_unreadable += 1
                self._blocked.add(_fold(name))
                continue
            if rel:
                self.pending_dirs.discard(name)
                if (not entries and self.knows_dirs and name not in self.dirs
                        and name not in self.top_names):
                    self.emit(CompareEntry(name + "/", EXTRA, is_dir=True))
            subdirs: list[tuple[str, str]] = []
            for entry in entries:
                if not rel and self.scope is not None and _fold(entry.name) not in self.scope:
                    self.result.outside += 1             # beside what was archived: not this archive's business
                    continue
                child = f"{rel}/{entry.name}" if rel else entry.name
                try:
                    link = entry.is_symlink() or entry.is_junction()
                    is_dir = not link and entry.is_dir(follow_symlinks=False)
                    is_file = not link and not is_dir and entry.is_file(follow_symlinks=False)
                except OSError:
                    link, is_dir, is_file = False, False, True       # let opening it say why
                if link:
                    self.result.links_skipped += 1
                    self._links.add(_fold(self.prefix + child))
                elif is_dir:
                    subdirs.append((child, entry.path))
                elif is_file:
                    self.file(self.prefix + child, entry)
            stack.extend(reversed(subdirs))

    def file(self, name: str, entry: os.DirEntry) -> None:
        self.check()
        meta = self.ledger.get(name)
        if meta is not None and name in self.pending:
            self.pending.discard(name)
            self.match(name, entry.path, meta)
            return
        if _FOLD:
            if self._folded is None:
                self._folded = {}
                for key in self.ledger:
                    self._folded.setdefault(key.lower(), []).append(key)
            folded = name.lower()
            if folded in self._folded:
                held = self._case.setdefault(folded, [])
                if len(held) < 2:
                    held.append((name, entry.path))      # decided once the whole folder has been seen
                    return
                self._case_crowded += 1
        self.extra(name, entry.path)

    def extra(self, name: str, path: str) -> None:
        try:
            size = os.stat(path).st_size
        except OSError:
            size = None
        self.emit(CompareEntry(name, EXTRA, folder_size=size))

    def match(self, name: str, path: str, meta: dict, spelled: str = "") -> None:
        """Compare the file at ``path`` with the archive's record of ``name``."""
        want = meta["size"]
        self.files_done += 1
        try:
            st = os.stat(path)
            if st.st_size != want:
                # A different size is a different file, and saying so needs no read: a file another program holds
                # open is still reported truthfully.
                self._advance(want)
                self.emit(CompareEntry(name, CHANGED, want, st.st_size, self._newer(meta, st), "different size"))
                return
            digest = self._hash(path, want)
        except FileNotFoundError:
            self.emit(CompareEntry(name, MISSING, want))
            return
        except OSError as exc:
            self.emit(CompareEntry(name, UNREADABLE, want, detail=_why_unreadable(exc)))
            return
        if digest == meta["sha256"]:
            if spelled:
                self.result.case_only += 1
            self.emit(CompareEntry(name, SAME, want, want))
        else:
            self.emit(CompareEntry(name, CHANGED, want, st.st_size, self._newer(meta, st),
                                   "same size, different content"))

    def _hash(self, path: str, want: int) -> str:
        digest = hashlib.sha256()
        read = 0
        with open(path, "rb", buffering=0) as fh:
            while True:
                self.check()
                chunk = fh.read(_CHUNK)
                if not chunk:
                    break
                digest.update(chunk)
                self.result.bytes_read += len(chunk)
                # A file that grew while it was read is not billed past its recorded size, so the bar cannot pass 100.
                self._advance(min(len(chunk), max(0, want - read)))
                read += len(chunk)
        self._advance(max(0, want - read))
        return digest.hexdigest()

    def _advance(self, n: int) -> None:
        self.bytes_done += n
        self.tick()

    @staticmethod
    def _newer(meta: dict, st: os.stat_result) -> str:
        then = meta.get("mtime_ns")
        if type(then) is not int or then <= 0:           # a bool is not a time; an old archive records none
            return ""
        gap = st.st_mtime_ns - then
        if gap == 0:
            return NEWER_NEITHER
        if abs(gap) <= _MTIME_SLACK_NS:
            return ""                                    # too close to call either way
        return NEWER_FOLDER if gap > 0 else NEWER_ARCHIVE

    # -- after the walk ------------------------------------------------------------------------------------------------
    def settle_capitals(self) -> None:
        """Names in the folder that differ from an archived name only by capitals. One such file for one archived name
        not found otherwise is that file; anything less clear is left as it looks: missing, and only in the folder."""
        unclear = self._case_crowded
        for folded, held in self._case.items():
            waiting = [key for key in self._folded[folded] if key in self.pending]
            if len(held) == 1 and len(waiting) == 1:
                spelled, path = held[0]
                self.pending.discard(waiting[0])
                self.match(waiting[0], path, self.ledger[waiting[0]], spelled=spelled)
                continue
            unclear += len(held) if waiting else 0
            for spelled, path in held:
                self.extra(spelled, path)
        if unclear:
            self.result.notes.append(
                f"{unclear:,} name{'' if unclear == 1 else 's'} in the folder differ from the archive's only by "
                f"capital letters in more than one way, so they were not matched.")

    def _behind(self, name: str, places: set[str]) -> bool:
        """Is ``name`` one of ``places`` or under one of them?"""
        if not places:
            return False
        folded = _fold(name)
        if folded in places:
            return True
        cut = folded.rfind("/")
        while cut > 0:
            if folded[:cut] in places:
                return True
            cut = folded.rfind("/", 0, cut)
        return False

    def settle_missing(self) -> None:
        if self.pending:
            for name, meta in self.ledger.items():           # the archive's own order
                if name not in self.pending:
                    continue
                self.check()
                self.files_done += 1
                self.bytes_done += meta["size"]
                if self._behind(name, self._links):
                    self.emit(CompareEntry(name, UNREADABLE, meta["size"],
                                           detail="behind a link to another place, and links are not followed"))
                elif self._behind(name, self._blocked):
                    self.emit(CompareEntry(name, UNREADABLE, meta["size"],
                                           detail="its folder could not be opened"))
                else:
                    self.emit(CompareEntry(name, MISSING, meta["size"]))
        for name in sorted(self.pending_dirs):
            if not (self._behind(name, self._links) or self._behind(name, self._blocked)):
                self.emit(CompareEntry(name + "/", MISSING, is_dir=True))

    def write_notes(self) -> None:
        r, notes = self.result, self.result.notes
        if r.case_only:
            notes.append(f"{r.case_only:,} file{'' if r.case_only == 1 else 's'} match but "
                         f"{'is' if r.case_only == 1 else 'are'} spelled with different capital letters in the "
                         f"folder.")
        if r.links_skipped:
            notes.append(f"{r.links_skipped:,} link{'' if r.links_skipped == 1 else 's'} to other places "
                         f"{'was' if r.links_skipped == 1 else 'were'} not followed.")
        if r.folders_unreadable:
            notes.append(f"{r.folders_unreadable:,} folder{'' if r.folders_unreadable == 1 else 's'} could not be "
                         f"opened, so what is inside was not compared.")
        if r.outside:
            notes.append(f"{r.outside:,} other item{'' if r.outside == 1 else 's'} in this folder "
                         f"{'is' if r.outside == 1 else 'are'} not part of the archive and "
                         f"{'was' if r.outside == 1 else 'were'} not compared.")


def compare_ledger(ledger: dict[str, dict], dirs: Iterable[str], folder: os.PathLike | str, *,
                   layout: str = AUTO, cancel=None, pause=None,
                   on_entry: Callable[[CompareEntry], None] | None = None,
                   on_progress: Callable[[int, int, int, int], None] | None = None,
                   max_listed: int = MAX_LISTED) -> FolderComparison:
    """Compare ``folder`` with a ledger (``{archive name: {"size", "sha256", ...}}``) and the archive's list of empty
    folders. Reads the folder only; writes nothing.

    ``on_entry`` is called with every file as it is compared, matching ones included, so a caller can stream a tree
    of any size; the result itself keeps only the differences, ``max_listed`` at most, and exact totals.
    ``on_progress(files done, files in the archive, bytes done, bytes in the archive)`` is called a few times a
    second. ``cancel`` and ``pause`` are ``threading.Event``-like; a cancel raises ``StageError("compare: cancelled")``
    like every other engine job.

    Raises ``ValueError`` when ``folder`` is not a folder or ``layout`` cannot apply, and
    :class:`AmbiguousFolderError` when it cannot tell which folder was archived.
    """
    t0 = time.monotonic()
    validate_ledger_entries(ledger)
    dirs = [d for d in dirs if isinstance(d, str)] if isinstance(dirs, (list, tuple)) else []
    root = extended_path(folder)
    if not os.path.isdir(root):
        raise ValueError(f"{folder} is not a folder")
    if cancel is not None and cancel.is_set():
        raise StageError("compare: cancelled")
    layout = resolve_layout(ledger, dirs, folder, layout)

    run = _Run(ledger, dirs, folder, layout, cancel, pause, on_entry, on_progress, max_listed)
    run.tick(final=False)
    run.walk(root)
    if _FOLD and run._case:
        run.settle_capitals()
    run.settle_missing()
    run.write_notes()
    run.bytes_done = run.total_bytes
    run.tick(final=True)
    run.result.elapsed_s = time.monotonic() - t0
    return run.result
