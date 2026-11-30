"""Compare a folder with an archive's ledger: is the folder still exactly what the archive holds?

The ledger in every ``.excmp`` records each file's size and SHA-256 (and, since K2, its modified time and the folders
that were empty). That is everything a comparison needs, so the archive's data is never unpacked: only the folder is
read, each file once, in pieces.

A wrong "identical" is the one answer this must never give, and every rule below exists because a reviewer produced
one (2026-11-30):

**A name in the folder is an archived name when it is that name letter for letter, or when two things are both
true: the names differ in capital letters only, and the file system says they are one file.** Neither half is
enough alone. Lower-casing by itself folded ``K`` (the Kelvin sign) into ``k``, which NTFS holds as two files, and
called a file that did not exist a match. Asking the file system by itself took ``LONGFI~1.TXT`` for
``LongFileNameHere.txt``, because an 8.3 alias opens the same file; a restore would create the alias as a name of
its own. So the folder is walked, each real entry is paired with at most one archived name as its folder is read
(nothing is held back for later, so there is no limit to pass), and what the archive names and the walk did not meet
is missing: ``README.TXT`` in a ledger that also holds ``Readme.txt``, in a folder that can hold only one of them.

**Everything the archive names ends with exactly one outcome.** Every file, and every folder it recorded as empty:
the same, changed, missing, not compared, or a link. A count is kept and checked before any answer is given; a
branch that says nothing about an archived name is an error, never an "identical" (an empty folder swapped for a
junction once fell through such a branch).

**Links are never followed, and a link nobody accounts for is a difference.** A junction or symbolic link in the
folder leads somewhere that is not the folder, so nothing behind it is listed or read. The archiver *does* follow
them, so a link added since would put new files into the next archive: the folder is not identical, and the link is
reported. Archived files that now sit behind a link are "not compared", never missing and never matching.

**A file is read with writers denied, and checked not to have moved.** Where Windows allows it the file is opened
so that nothing can write to it meanwhile (`sharedread`); a file somebody already has open for writing is read
twice. Either way the open handle's size and modified time are taken before and after, and a file that changed
under the read is "not compared".

**Which folder was archived is never decided by a sample.** See :func:`resolve_layout`.

**Only validated names are looked up, and nothing is written.** A ledger key comes out of the archive; it reaches
the file system only after `safepath` has passed it, and never through a link. Not a byte or a timestamp changes.
"""

from __future__ import annotations

import hashlib
import os
import stat as _stat
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import BinaryIO, Callable, Iterable

from . import sharedread
from .safepath import UnsafePathError, safe_relpath
from .stages.base import StageError
from .verify import validate_ledger_entries

SAME = "same"
CHANGED = "changed"
MISSING = "missing"
EXTRA = "extra"
UNREADABLE = "unreadable"
#: A link in the folder that the archive does not account for. It is not followed, so it is a difference in itself.
LINK = "link"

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
_REPARSE_POINT = 0x400
#: The "name surrogate" bit of a reparse tag: the entry stands for another place (a symbolic link, a junction, a
#: mount point). A OneDrive placeholder or a deduplicated file is a reparse point too, but it is its own content.
_NAME_SURROGATE = 0x20000000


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
    """One file (or empty folder, or link) and how the two sides agree about it.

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
    #: Files that were not compared: they could not be opened or read, they changed while they were being read, or
    #: they sit behind a link. Never counted as changed, and never as matching.
    unreadable: int = 0
    #: Empty folders the archive records that the folder lacks, and empty folders only the folder has.
    missing_dirs: int = 0
    extra_dirs: int = 0
    #: Empty folders the archive records that could not be looked at (behind a link, or in a folder that would not
    #: open). Like ``unreadable``: not a difference, and not a match.
    unreadable_dirs: int = 0
    #: What became of each folder the archive records as empty: ``SAME`` (it is there; if it holds files now, they
    #: are listed as only in the folder), ``MISSING``, ``UNREADABLE`` or ``LINK``. Every one of them is in here.
    folder_outcomes: dict[str, str] = field(default_factory=dict)
    #: Links in the folder that the archive does not account for. Each one is a difference.
    extra_links: int = 0
    #: Files that match but are spelled differently in the folder, as far as Windows is concerned the same name
    #: (counted in ``same``).
    case_only: int = 0
    #: The differences, in the order found, at most ``MAX_LISTED`` of them. Matching files are counted, not listed.
    entries: list[CompareEntry] = field(default_factory=list)
    #: Differences beyond the ones in ``entries``.
    not_listed: int = 0
    #: ``PARENT`` only: other things in the folder that the archive does not cover. Counted, not walked.
    outside: int = 0
    #: Every link met, accounted for by the archive or not.
    links_skipped: int = 0
    folders_unreadable: int = 0
    bytes_read: int = 0
    elapsed_s: float = 0.0
    notes: list[str] = field(default_factory=list)

    @property
    def differences(self) -> int:
        return (self.changed + self.missing + self.extra + self.missing_dirs + self.extra_dirs
                + self.extra_links)

    @property
    def complete(self) -> bool:
        """Every file of the archive and of the folder was really compared: each archived file has an answer (the
        same, changed or missing), and nothing was left unread. A result whose counts do not cover every archived
        file is not complete, however it came to be."""
        return (self.same + self.changed + self.missing == self.files_in_archive
                and not (self.unreadable or self.unreadable_dirs or self.folders_unreadable))

    @property
    def identical(self) -> bool:
        """Every archived file is in the folder and the same, every archived empty folder is there, and the folder
        holds nothing else. It is a claim about every file, so it is only made when that many matches are counted:
        an empty or inconsistent result can never make it."""
        return (self.files_in_archive > 0 and self.same == self.files_in_archive and self.complete
                and self.differences == 0
                and all(outcome == SAME for outcome in self.folder_outcomes.values()))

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

        def also(count: int, thing: str, one: str, many: str) -> None:
            if count:
                parts.append(f"{count:,} {thing}{'' if count == 1 else 's'} {one if count == 1 else many}")

        say(self.changed, "differs", "differ")
        say(self.missing, "is missing from the folder", "are missing from the folder")
        say(self.extra, "is only in the folder", "are only in the folder")
        say(self.unreadable, "could not be compared", "could not be compared")
        also(self.missing_dirs, "empty folder", "is missing from the folder", "are missing from the folder")
        also(self.extra_dirs, "empty folder", "is only in the folder", "are only in the folder")
        also(self.unreadable_dirs, "empty folder", "could not be compared", "could not be compared")
        also(self.extra_links, "link", "in the folder was not compared", "in the folder were not compared")
        also(self.folders_unreadable, "folder", "could not be opened", "could not be opened")
        return ", ".join(parts) + "."


def extended_path(path: os.PathLike | str) -> str:
    """``path`` in the form Windows accepts past 260 characters. Unchanged elsewhere."""
    text = os.path.abspath(os.fspath(path))
    if sys.platform != "win32" or text.startswith("\\\\?\\"):
        return text
    if text.startswith("\\\\"):
        return "\\\\?\\UNC\\" + text[2:]
    return "\\\\?\\" + text


def _is_link(st: os.stat_result) -> bool:
    """Does this entry (from ``lstat``, or a directory entry's own unfollowed ``stat``) stand for another place?

    Read from the file attributes and the reparse tag, which every supported Python fills in: the method on
    ``os.DirEntry`` that answers this for junctions only exists from 3.12.
    """
    if _stat.S_ISLNK(st.st_mode):
        return True
    return bool(getattr(st, "st_file_attributes", 0) & _REPARSE_POINT
                and getattr(st, "st_reparse_tag", 0) & _NAME_SURROGATE)


def _case_only(a: str, b: str) -> bool:
    """Do two names differ in capital letters and in nothing else? Letter for letter, so the same length: an 8.3
    alias (``LONGFI~1.TXT``) is another spelling altogether, not a difference of capitals. Never enough by itself to
    call two names one file (it calls the Kelvin sign a ``k``); the file system has to agree."""
    return len(a) == len(b) and a.lower() == b.lower()


#: Said of an archived name that `safepath` refuses: a name the restore would never create is not looked for, and
#: nothing is claimed about it.
_INVALID_NAME = "its name in the archive is not a valid file name, so it was not compared"


def _folder_names(dirs: object) -> list[str]:
    """The archive's empty folders, as a list of names, from whatever iterable they came in. Taken in full before
    anything is built from them: a set or a generator once fell through a list-or-tuple check as "no folders", and
    the folder that had gone went unreported. A bare string, or anything that is not names, is refused, not guessed
    at."""
    if dirs is None:
        return []
    refusal = ("the archive's list of empty folders is not a list of names, so the folder cannot be compared "
               "with it")
    if isinstance(dirs, (str, bytes)):
        raise ValueError(refusal)
    try:
        names = list(dirs)
    except TypeError as exc:
        raise ValueError(refusal) from exc
    if any(not isinstance(name, str) for name in names):
        raise ValueError(refusal)
    return names


def _identity(st: os.stat_result) -> tuple[int, int] | None:
    """What makes two ``stat`` results one file, or None when this file system does not say."""
    return (st.st_dev, st.st_ino) if st.st_ino else None


def _open(path: str) -> tuple[BinaryIO, str]:
    """Open a file to be compared, with writers denied where that can be had (see `sharedread`)."""
    return sharedread.open_for_archive(path)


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


def _parts(name: str, drop: int = 0) -> tuple[str, ...] | None:
    """An archive name as path parts that are safe to look up, or None. ``drop`` leaves out the leading parts."""
    try:
        parts = safe_relpath(name).parts
    except UnsafePathError:
        return None
    return parts[drop:] or None


def _finds(root: str, ledger: dict[str, dict], drop: int, skip_first: str | None = None) -> bool:
    """Does any of the archive's files exist under ``root``, read with the first ``drop`` parts of each name left
    out? Every name is tried, not a sample; a folder found to be absent is asked about once, so a tree that is not
    there costs one look per folder, not one per file. ``skip_first`` leaves out names whose first looked-up part is
    that one."""
    absent: set[tuple[str, ...]] = set()
    present: set[tuple[str, ...]] = set()
    for name in ledger:
        parts = _parts(name, drop)
        if parts is None or parts[0] == skip_first:
            continue
        here, ok = root, True
        for depth in range(1, len(parts)):
            prefix = parts[:depth]
            here = os.path.join(here, parts[depth - 1])
            if prefix in present:
                continue
            if prefix in absent or not os.path.isdir(here):
                absent.add(prefix)
                ok = False
                break
            present.add(prefix)
        if ok and os.path.lexists(os.path.join(here, parts[-1])):
            return True
    return False


def resolve_layout(ledger: dict[str, dict], dirs: list[str], folder: os.PathLike | str,
                   layout: str = AUTO) -> str:
    """``INSIDE`` or ``PARENT`` for this folder. See the constants.

    The name of the folder is not evidence (a restored copy gets renamed); what is in it is.

    ``INSIDE`` reads the whole folder: every file in it is matched or is "only in the folder", so nothing can hide.
    ``PARENT`` reads only the folder of the archived name and counts everything beside it as none of the archive's
    business, and that is where a wrong guess turns changed files into an "identical". So ``PARENT`` is chosen only
    when the other reading finds *nothing*: not one of the archive's files, and not one of the names at the top of
    the archived folder, anywhere beside it. That is checked against every name, not a sample (a sample of 200 once
    read a folder holding 800 changed files and a stale copy as the stale copy alone). When both readings find
    something: :class:`AmbiguousFolderError`.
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
    top_parts = _parts(only)
    if top_parts is None or len(top_parts) != 1:
        return INSIDE                                    # a name that cannot be looked up is not in any folder
    top_path = os.path.join(root, only)
    try:
        top_stat = os.lstat(top_path)
    except OSError:
        return INSIDE                                    # nothing called that here: this is the archived folder
    if not (_stat.S_ISDIR(top_stat.st_mode) or _is_link(top_stat)):
        return INSIDE

    # The names at the top of the archived folder, every one of them. One of them found beside the folder of the
    # archived name means this folder holds archived things directly. (`nested`: one of them IS that folder, as in
    # a `foo/foo/…` archive; then the archive's files may also be found by reading this folder as the archived one.)
    beside = nested = False
    top_ident = _identity(top_stat)
    seen: set[str] = set()
    for names in (ledger, dirs):
        for name in names:
            parts = _parts(name, 1)
            if parts is None or parts[0] in seen:
                continue
            seen.add(parts[0])
            try:
                ident = _identity(os.lstat(os.path.join(root, parts[0])))
            except OSError:
                continue                                 # not in this folder
            if (ident == top_ident) if ident is not None and top_ident is not None else (parts[0] == only):
                nested = True
            else:
                beside = True
                break
        if beside:
            break
    as_inside = beside or (nested and _finds(root, ledger, 1))
    if not _finds(root, ledger, 0):
        # Read as "holds the archived folder" it finds no file at all. Read whole, nothing can hide.
        return INSIDE if as_inside else PARENT
    if as_inside:
        raise AmbiguousFolderError(Path(folder), only)
    return PARENT


class _Run:
    """One comparison. State lives here so the walk, the hashing and the leftovers share it without ten arguments."""

    def __init__(self, ledger, dirs, folder, root, layout, cancel, pause, on_entry, on_progress, max_listed):
        self.ledger = ledger
        self.root = root
        self.cancel, self.pause = cancel, pause
        self.on_entry, self.on_progress = on_entry, on_progress
        self.max_listed = max_listed
        self.result = FolderComparison(folder=Path(folder), layout=layout, files_in_archive=len(ledger))
        # What became of each archived file, by name. A name not in here has not been met yet; a name is put in once,
        # in one place (`_file_is`), and the whole of it is checked against the ledger before any answer (`audit`).
        self.outcomes: dict[str, str] = {}
        # An archive made before K2 records neither modified times nor empty folders: an empty folder in the tree
        # then says nothing about a difference.
        first = next(iter(ledger.values()), {})
        self.knows_dirs = bool(dirs) or "mtime_ns" in first
        tops = _tops(ledger, dirs)
        self.top_names = set(tops)
        self.inside = layout == INSIDE
        self.drop = 1 if self.inside else 0
        self.prefix = next(iter(tops)) + "/" if self.inside else ""
        # The folders the archive records as empty. The archived folder itself is the one given, not one of them.
        self.dirs = set(dirs) - {self.prefix.rstrip("/")} if self.inside else set(dirs)
        self.pending_dirs = set(self.dirs)
        self.total_bytes = sum(meta["size"] for meta in ledger.values())
        self.bytes_done = 0
        self.files_done = 0
        self._last_tick = 0.0
        # Lowered archive name -> the archive's own spellings of it, in the archive's order. Only ever a hint to
        # where a differently capitalised name might be: the file system has the last word (`_is_same`).
        self._by_fold: dict[str, list[str]] | None = None
        self._dirs_by_fold: dict[str, list[str]] | None = None
        self._links: dict[str, tuple[int, int] | None] = {}      # link's name as an archive name -> its identity
        self._accounted: set[str] = set()                        # links the archive has FILES behind
        self._reported: set[str] = set()                         # links already reported, as an empty folder's fate
        self._blocked: set[str] = set()                          # folders that could not be opened, by name ...
        self._blocked_ids: set[tuple[int, int]] = set()          # ... and by what the file system calls them
        self._blocked_real: set[str] = set()                     # ... or by real path, where it calls them nothing
        self._file_dirs_by_fold: dict[str, set[str]] | None = None   # lowered name -> folders that archived files are in
        self._dir_states: dict[tuple[str, ...], tuple[str, os.stat_result | None]] = {}
        self._respelled: dict[str, str] = {}                     # a top entry's own spelling -> the archive's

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
            if entry.status == LINK:
                r.extra_links += 1
            elif entry.is_dir:
                if entry.status == MISSING:
                    r.missing_dirs += 1
                elif entry.status == EXTRA:
                    r.extra_dirs += 1
                else:
                    r.unreadable_dirs += 1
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

    def _file_is(self, entry: CompareEntry) -> None:
        """The one place an archived file gets its outcome. Twice for one name is a fault, and no answer is given."""
        if entry.name in self.outcomes:
            raise RuntimeError(f"internal error in the comparison: {entry.name!r} was given an outcome twice, so no "
                               f"answer is given. Please report this")
        self.outcomes[entry.name] = entry.status
        self.emit(entry)

    def _folder_is(self, name: str, outcome: str, detail: str = "") -> None:
        """Record what became of a folder the archive holds as empty, and report it unless it is simply there."""
        if name in self.result.folder_outcomes:
            raise RuntimeError(f"internal error in the comparison: the empty folder {name!r} was given an outcome "
                               f"twice, so no answer is given. Please report this")
        self.pending_dirs.discard(name)
        self.result.folder_outcomes[name] = outcome
        if outcome == LINK:
            self.emit(CompareEntry(name, LINK, detail=detail))
        elif outcome != SAME:
            self.emit(CompareEntry(name + "/", outcome, detail=detail, is_dir=True))

    # -- the walk ----------------------------------------------------------------------------------------------------
    def _scope(self) -> dict[tuple[int, int] | str, str] | None:
        """``PARENT`` only: which of the folder's own entries are the archived things. Asked of the file system, by
        looking each archived top name up: an entry is one of them when it is the same file under the same name,
        capital letters aside."""
        if self.inside:
            return None
        scope: dict[tuple[int, int] | str, str] = {}
        for top in self.top_names:
            parts = _parts(top)
            if parts is None or len(parts) != 1:
                continue
            scope[top] = top                             # letter for letter always counts
            try:
                ident = _identity(os.lstat(os.path.join(self.root, top)))
            except OSError:
                continue
            if ident is not None:
                scope.setdefault(ident, top)
        return scope

    def _top_for(self, entry: os.DirEntry, scope: dict) -> str | None:
        """The archived top name this entry of the folder is, or None when it is something else."""
        if entry.name in scope:
            return entry.name
        try:
            ident = _identity(os.lstat(entry.path))
        except OSError:
            return None
        if ident is not None:
            top = scope.get(ident)
            # The same folder to Windows is not enough: `LONGDI~1` is the same folder as `LongDirectoryName`.
            return top if top is not None and _case_only(entry.name, top) else None
        for top in self.top_names:                       # a file system that numbers nothing: ask for the real names
            if _case_only(entry.name, top):
                try:
                    if os.path.realpath(os.path.join(self.root, top)) == os.path.realpath(entry.path):
                        return top
                except OSError:
                    pass
        return None

    def walk(self) -> None:
        scope = self._scope()
        stack: list[tuple[str, str]] = [("", self.root)]
        while stack:
            rel, path = stack.pop()
            self.check()
            name = self.prefix + rel
            try:
                with os.scandir(path) as scan:
                    entries = sorted(scan, key=lambda e: e.name)
            except OSError as exc:
                if not rel:
                    raise ValueError(f"{self.result.folder} could not be opened: "
                                     f"{_why_unreadable(exc)}") from exc
                self.result.folders_unreadable += 1
                self._blocked.add(name)
                try:
                    ident = _identity(os.lstat(path))
                except OSError:
                    ident = None
                if ident is not None:
                    self._blocked_ids.add(ident)
                else:
                    try:
                        self._blocked_real.add(os.path.realpath(path))
                    except OSError:
                        pass
                continue
            if rel:
                self._met_folder(name, path, empty=not entries)
            subdirs: list[tuple[str, str]] = []
            for entry in entries:
                spelled = entry.name
                if not rel and scope is not None:
                    top = self._top_for(entry, scope)
                    if top is None:
                        self.result.outside += 1         # beside what was archived: not this archive's business
                        continue
                    if top != spelled:
                        self._respelled[spelled] = top
                        spelled = top                    # the same folder to Windows: read under the archive's name
                child = f"{rel}/{spelled}" if rel else spelled
                try:
                    st = entry.stat(follow_symlinks=False)
                    link = _is_link(st)
                    is_dir = not link and _stat.S_ISDIR(st.st_mode)
                    is_file = not link and _stat.S_ISREG(st.st_mode)
                except OSError:
                    link, is_dir, is_file = False, False, True       # let opening it say why
                if link:
                    self.result.links_skipped += 1
                    try:
                        self._links[self.prefix + child] = _identity(os.lstat(entry.path))
                    except OSError:
                        self._links[self.prefix + child] = None
                elif is_dir:
                    subdirs.append((child, entry.path))
                elif is_file:
                    self.file(self.prefix + child, entry.path)
            stack.extend(reversed(subdirs))

    def _met_folder(self, name: str, path: str, empty: bool) -> None:
        """A real folder of the folder, as it is entered. If the archive records it as empty, it is there: that is
        its outcome, and anything it holds now is reported file by file as only in the folder."""
        if name in self.pending_dirs:
            if not self._holds_files_as_another(name, path):
                return self._folder_is(name, SAME)
        elif self.pending_dirs:
            if self._dirs_by_fold is None:
                self._dirs_by_fold = {}
                for known in self.dirs:
                    self._dirs_by_fold.setdefault(known.lower(), []).append(known)
            for known in self._dirs_by_fold.get(name.lower(), ()):
                if (known in self.pending_dirs and len(known) == len(name) and self._is_same(known, path)
                        and not self._holds_files_as_another(known, path)):
                    return self._folder_is(known, SAME)          # the same folder, in other capitals
        if empty and self.knows_dirs and name not in self.dirs and name not in self.top_names:
            self.emit(CompareEntry(name + "/", EXTRA, is_dir=True))

    def _holds_files_as_another(self, known: str, path: str) -> bool:
        """Is the real folder at ``path`` also the folder of archived FILES, under a spelling other than ``known``?

        An archive from a system where `e` and `E` are two folders can hold files in `e` and record `E` as empty. A
        Windows folder holds one of them. That one is the folder of the files; it is not, as well, the empty one,
        which is then missing (it stays unmet here, and is settled as that)."""
        if self._file_dirs_by_fold is None:
            self._file_dirs_by_fold = {}
            seen: set[str] = set()
            for key in self.ledger:
                cut = key.rfind("/")
                while cut > 0 and key[:cut] not in seen:
                    seen.add(key[:cut])
                    self._file_dirs_by_fold.setdefault(key[:cut].lower(), set()).add(key[:cut])
                    cut = key.rfind("/", 0, cut)
        return any(other != known and len(other) == len(known) and self._is_same(other, path)
                   for other in self._file_dirs_by_fold.get(known.lower(), ()))

    def file(self, name: str, path: str) -> None:
        self.check()
        meta = self.ledger.get(name)
        if meta is not None and name not in self.outcomes:
            return self.match(name, path, meta)
        if self._by_fold is None:
            self._by_fold = {}
            for known in self.ledger:
                self._by_fold.setdefault(known.lower(), []).append(known)
        for known in self._by_fold.get(name.lower(), ()):
            # The first archived spelling still unmet takes the file; a second one has no file left and is missing.
            if known not in self.outcomes and len(known) == len(name) and self._is_same(known, path):
                return self.match(known, path, self.ledger[known], spelled=True)
        self.extra(name, path)

    def _is_same(self, known: str, path: str) -> bool:
        """Is the archived name ``known`` the entry at ``path``, as far as the file system is concerned? Called only
        for names that differ from the entry's own in capitals alone; this is the other half of the rule. The archived
        name is looked up as the archive spells it, through real folders only, and has to be that very entry."""
        parts = _parts(known, self.drop)
        if parts is None or self._dir_state(parts[:-1])[0] != "ok":
            return False
        theirs_path = os.path.join(self.root, *parts)
        try:
            theirs, mine = os.lstat(theirs_path), os.lstat(path)
        except OSError:
            return False
        if _is_link(theirs):
            return False
        a, b = _identity(theirs), _identity(mine)
        if a is not None and b is not None:
            return a == b
        try:                                             # a file system that numbers nothing: ask for the real names
            return os.path.realpath(theirs_path) == os.path.realpath(path)
        except OSError:
            return False

    def extra(self, name: str, path: str) -> None:
        try:
            size = os.stat(path).st_size
        except OSError:
            size = None
        self.emit(CompareEntry(name, EXTRA, folder_size=size))

    # -- one file --------------------------------------------------------------------------------------------------
    def match(self, name: str, path: str, meta: dict, spelled: bool = False) -> None:
        """Compare the file at ``path`` with the archive's record of ``name``. Exactly one outcome, whatever happens."""
        want = meta["size"]
        if _parts(name) is None:
            # The folder holds a file where this name points, and the name is one the restore would refuse (`..`, a
            # drive letter, a trailing dot, a device name). Nothing is claimed about such a name: not compared.
            return self._unmet(CompareEntry(name, UNREADABLE, want, detail=_INVALID_NAME))
        self.files_done += 1
        try:
            fh, how = _open(path)
        except FileNotFoundError:
            self._advance(want)
            self._file_is(CompareEntry(name, MISSING, want))
            return
        except OSError as exc:
            # It cannot be opened, but its size can still be asked for, and a different size is a different file:
            # a file another program holds open is still reported truthfully when that is all it takes.
            self._advance(want)
            try:
                st = os.stat(path)
            except OSError:
                st = None
            if st is not None and st.st_size != want:
                self._file_is(CompareEntry(name, CHANGED, want, st.st_size, self._newer(meta, st), "different size"))
            else:
                self._file_is(CompareEntry(name, UNREADABLE, want, detail=_why_unreadable(exc)))
            return
        try:
            with fh:
                before = os.fstat(fh.fileno())           # of the handle being read, not of the name
                if before.st_size != want:
                    self._advance(want)
                    self._file_is(CompareEntry(name, CHANGED, want, before.st_size, self._newer(meta, before),
                                           "different size"))
                    return
                digest, read = self._digest(fh, want)
                after = os.fstat(fh.fileno())
            moved = (read != before.st_size or after.st_size != before.st_size
                     or after.st_mtime_ns != before.st_mtime_ns)
            if not moved and how != sharedread.STABLE:
                # Writers were not denied: somebody already had it open for writing, or this is not Windows. One
                # read then proves nothing, and neither do the size and the date (a writer can put both back). Read
                # it again, as the archiver does, and take the two reads' word only when they agree.
                with open(path, "rb") as again:
                    second, _read = self._digest(again, 0)
                    last = os.fstat(again.fileno())
                moved = (second != digest or last.st_size != before.st_size
                         or last.st_mtime_ns != before.st_mtime_ns)
        except OSError as exc:
            self._file_is(CompareEntry(name, UNREADABLE, want, detail=_why_unreadable(exc)))
            return
        if moved:
            self._file_is(CompareEntry(name, UNREADABLE, want,
                                   detail="changed while it was being read, so it was not compared"))
        elif digest == meta["sha256"]:
            if spelled:
                self.result.case_only += 1
            self._file_is(CompareEntry(name, SAME, want, want))
        else:
            self._file_is(CompareEntry(name, CHANGED, want, before.st_size, self._newer(meta, before),
                                   "same size, different content"))

    def _digest(self, fh: BinaryIO, bill: int) -> tuple[str, int]:
        """SHA-256 of everything ``fh`` yields, and how many bytes that was. Progress is billed up to ``bill``."""
        digest = hashlib.sha256()
        read = 0
        while True:
            self.check()
            chunk = fh.read(_CHUNK)
            if not chunk:
                break
            digest.update(chunk)
            self.result.bytes_read += len(chunk)
            # A file that grew while it was read is not billed past its recorded size, so the bar cannot pass 100.
            self._advance(min(len(chunk), max(0, bill - read)))
            read += len(chunk)
        self._advance(max(0, bill - read))
        return digest.hexdigest(), read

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

    # -- after the walk: what the archive names and the walk did not meet ------------------------------------------
    def _link_like(self, st: os.stat_result | None, name: str) -> list[str]:
        """The links the walk met that are this one: by what the file system calls it, or by name."""
        ident = _identity(st) if st is not None else None
        return [link for link, link_ident in self._links.items()
                if link == name or (ident is not None and ident == link_ident)]

    def _dir_state(self, parts: tuple[str, ...]) -> tuple[str, os.stat_result | None, int]:
        """What the folders ``parts`` (under the root, as the archive spells them) are: "ok" when every one is a real
        folder, else "absent", "link" or "blocked" for the first that is not, with that one's ``lstat`` and how many
        parts down it is. Each folder is asked about once."""
        here = self.root
        st = None
        for depth in range(1, len(parts) + 1):
            prefix = parts[:depth]
            here = os.path.join(here, parts[depth - 1])
            known = self._dir_states.get(prefix)
            if known is None:
                try:
                    st = os.lstat(here)
                except (FileNotFoundError, NotADirectoryError):
                    known = ("absent", None)
                except OSError:
                    known = ("blocked", None)
                else:
                    known = ("link" if _is_link(st) else "ok" if _stat.S_ISDIR(st.st_mode) else "absent", st)
                self._dir_states[prefix] = known
            state, st = known
            if state != "ok":
                return state, st, depth
        return "ok", st, len(parts)

    def _unwalked(self, parts: tuple[str, ...], name: str) -> bool:
        """Is one of these folders (all real, by `_dir_state`) one the walk could not open?"""
        if not self._blocked:
            return False
        if self._behind(name, self._blocked):
            return True
        for depth in range(1, len(parts) + 1):
            st = self._dir_states.get(parts[:depth], ("", None))[1]
            if st is None:
                continue
            ident = _identity(st)
            if ident is not None:
                if ident in self._blocked_ids:
                    return True
            elif self._blocked_real:                     # a file system that numbers nothing: ask for the real name
                try:
                    if os.path.realpath(os.path.join(self.root, *parts[:depth])) in self._blocked_real:
                        return True
                except OSError:
                    pass
        return False

    def _behind(self, name: str, places: set[str]) -> bool:
        """Is ``name`` one of ``places`` or under one of them?"""
        if not places:
            return False
        if name in places:
            return True
        cut = name.rfind("/")
        while cut > 0:
            if name[:cut] in places:
                return True
            cut = name.rfind("/", 0, cut)
        return False

    def _settle(self, name: str, meta: dict) -> None:
        """An archived file the walk did not meet. It is missing, unless it is somewhere that could not be looked at:
        behind a link, or in a folder that would not open. Always exactly one outcome.

        A file that IS there under another spelling the walk did not accept (an 8.3 alias, say) is missing too: the
        folder does not hold that name, and the file it does hold has been reported under its own."""
        want = meta["size"]
        parts = _parts(name, self.drop)
        if parts is None:
            return self._unmet(CompareEntry(name, UNREADABLE, want, detail=_INVALID_NAME))
        state, st, depth = self._dir_state(parts[:-1])
        if state == "absent":
            return self._unmet(CompareEntry(name, MISSING, want))
        if state == "link":
            # The archive holds a file behind this link: the link is accounted for, the file is not compared.
            self._accounted.update(self._link_like(st, self.prefix + "/".join(parts[:depth])))
            return self._unmet(CompareEntry(
                name, UNREADABLE, want, detail="behind a link to another place, and links are not followed"))
        if state == "blocked" or self._unwalked(parts[:-1], name):
            return self._unmet(CompareEntry(name, UNREADABLE, want, detail="its folder could not be opened"))
        try:
            st = os.lstat(os.path.join(self.root, *parts))
        except (FileNotFoundError, NotADirectoryError):
            return self._unmet(CompareEntry(name, MISSING, want))
        except OSError as exc:
            return self._unmet(CompareEntry(name, UNREADABLE, want, detail=_why_unreadable(exc)))
        if _is_link(st):
            self._accounted.update(self._link_like(st, name))
            return self._unmet(CompareEntry(
                name, UNREADABLE, want, detail="it is a link to another place, and links are not followed"))
        return self._unmet(CompareEntry(name, MISSING, want))

    def _unmet(self, entry: CompareEntry) -> None:
        self.files_done += 1
        self.bytes_done += entry.archive_size or 0
        self._file_is(entry)

    def _settle_folder(self, name: str) -> None:
        """A folder the archive records as empty that the walk did not enter. Always exactly one outcome: silence
        here once made a folder whose empty `cache` had been swapped for a junction "identical"."""
        parts = _parts(name, self.drop)
        if parts is None:
            return self._folder_is(name, UNREADABLE, "its name in the archive is not a valid folder name, so it was "
                                                     "not compared")
        state, st, depth = self._dir_state(parts)
        if state == "absent":
            return self._folder_is(name, MISSING)
        if state == "link" and depth == len(parts):
            # The folder itself is a link now. The archive holds nothing behind it (it was empty), so nothing accounts
            # for the link: it is a difference, reported once, under the archive's name for it.
            self._reported.update(self._link_like(st, name))
            return self._folder_is(name, LINK,
                                   "a link to another place, where the archive has an empty folder. Links are not "
                                   "followed, so what it leads to was not compared")
        if state == "link":
            # Behind a link. Not looked at; and unless the archive also holds a FILE behind that link, the link is
            # reported as one the archive has nothing for.
            return self._folder_is(name, UNREADABLE, "behind a link to another place, and links are not followed")
        if state == "blocked" or self._unwalked(parts, name):
            return self._folder_is(name, UNREADABLE, "it is in a folder that could not be opened")
        # A folder is there that the file system reaches by this name, and the walk did not take it for this one:
        # an 8.3 alias, or it appeared since. The folder does not hold this name.
        return self._folder_is(name, MISSING)

    def settle(self) -> None:
        if len(self.outcomes) != len(self.ledger):
            for name, meta in self.ledger.items():       # the archive's own order
                if name not in self.outcomes:
                    self.check()
                    self._settle(name, meta)
        for name in sorted(self.pending_dirs):
            self.check()
            self._settle_folder(name)
        for name in self._links:
            if name not in self._accounted and name not in self._reported:
                self.emit(CompareEntry(
                    name, LINK,
                    detail="a link to another place. Links are not followed, so what it leads to was not compared"))

    def audit(self) -> None:
        """Before any answer: does every archived file, and every archived empty folder, have exactly one outcome -
        by NAME, not by count - and do the totals in the result say the same? A branch that said nothing about a
        name would otherwise read as "nothing differs", and totals alone are fooled by one name reported twice and
        another not at all."""
        r = self.result
        files = self.outcomes.keys() ^ self.ledger.keys()
        folders = r.folder_outcomes.keys() ^ self.dirs
        if files or folders:
            raise RuntimeError(
                f"internal error in the comparison: {len(files):,} archived file(s) and {len(folders):,} archived "
                f"empty folder(s) are not accounted for in the result, so no answer is given. Please report this")
        said = {SAME: 0, CHANGED: 0, MISSING: 0, UNREADABLE: 0}
        for outcome in self.outcomes.values():
            said[outcome] = said.get(outcome, 0) + 1
        of_folders = list(r.folder_outcomes.values())
        if (said != {SAME: r.same, CHANGED: r.changed, MISSING: r.missing, UNREADABLE: r.unreadable}
                or of_folders.count(MISSING) != r.missing_dirs or of_folders.count(UNREADABLE) != r.unreadable_dirs):
            raise RuntimeError(
                "internal error in the comparison: the totals do not agree with what was recorded for each archived "
                "name (some are not accounted for, or were counted twice), so no answer is given. Please report this")

    def write_notes(self) -> None:
        r, notes = self.result, self.result.notes
        if r.case_only:
            notes.append(f"{r.case_only:,} file{' matches' if r.case_only == 1 else 's match'} but "
                         f"{'is' if r.case_only == 1 else 'are'} spelled with different capital letters in the "
                         f"folder.")
        for spelled, top in self._respelled.items():
            notes.append(f"\"{top}\" is spelled \"{spelled}\" in this folder (different capital letters, the same "
                         f"name to Windows).")
        accounted = len(self._accounted)
        if accounted:
            notes.append(f"{accounted:,} link{'' if accounted == 1 else 's'} to other places "
                         f"{'was' if accounted == 1 else 'were'} not followed, so the archived files behind "
                         f"{'it' if accounted == 1 else 'them'} were not compared.")
        if r.extra_links:
            names = [e.name for e in r.entries if e.status == LINK][:5]
            more = r.extra_links - len(names)
            notes.append(f"{r.extra_links:,} link{'' if r.extra_links == 1 else 's'} in the folder "
                         f"{'was' if r.extra_links == 1 else 'were'} not compared: {', '.join(names)}"
                         f"{f' and {more:,} more' if more > 0 else ''}. Links are never followed, and the archive "
                         f"holds no file for {'this one' if r.extra_links == 1 else 'these'}.")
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

    Raises ``ValueError`` when ``folder`` is not a folder, the ledger lists no files or ``layout`` cannot apply, and
    :class:`AmbiguousFolderError` when it cannot tell which folder was archived. Raises ``RuntimeError`` rather than
    answer when its own count of outcomes does not cover everything the archive names.
    """
    t0 = time.monotonic()
    validate_ledger_entries(ledger)
    if not ledger:
        # "All 0 files match" would be true and worthless: nothing was compared, so nothing is called identical.
        raise ValueError("this archive lists no files, so there is nothing to compare a folder with")
    dirs = _folder_names(dirs)
    root = extended_path(folder)
    if not os.path.isdir(root):
        raise ValueError(f"{folder} is not a folder")
    if cancel is not None and cancel.is_set():
        raise StageError("compare: cancelled")
    layout = resolve_layout(ledger, dirs, folder, layout)

    run = _Run(ledger, dirs, folder, root, layout, cancel, pause, on_entry, on_progress, max_listed)
    run.tick(final=False)
    run.walk()
    run.settle()
    run.audit()
    run.write_notes()
    run.bytes_done = run.total_bytes
    run.tick(final=True)
    run.result.elapsed_s = time.monotonic() - t0
    return run.result
