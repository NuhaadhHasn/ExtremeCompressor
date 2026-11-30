"""Compare a folder with an archive's ledger: is the folder still exactly what the archive holds?

The ledger in every ``.excmp`` records each file's size and SHA-256 (and, since K2, its modified time and the folders
that were empty). That is everything a comparison needs, so the archive's data is never unpacked: only the folder is
read, each file once, in pieces.

A wrong "identical" is the one answer this must never give, and every rule below exists because a reviewer produced
one (2026-11-30):

**The file system decides what a name is, never this module.** Two names are the same file when Windows says so:
the folder is walked, a walked file whose name is in the ledger letter for letter is that file, and for whatever is
left the archive's name is looked up on disk and the *real* name of what was found is read back
(``os.path.realpath``) and checked to be the same file (``os.path.samestat``). Lower-casing names here folded
``K`` (the Kelvin sign) into ``k``, which NTFS holds as two files, and reported a file that did not exist as
matching. Walking first also settles what looking names up cannot: ``Readme.txt`` and ``README.TXT`` in one ledger
both resolve to the single file a Windows folder can hold, and one of them is in truth missing.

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
#: Files (and empty folders) found in the folder under no archived name are held back, this many at most, until the
#: whole folder has been seen: an archived name may yet turn out to be one of them, spelled differently. Past this
#: the folder is so unlike the archive that the answer is "different" whatever a few spellings turn out to be, and
#: the rest are reported as they are met.
_HELD = 50_000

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
        """Every file of the archive and of the folder was really compared."""
        return not (self.unreadable or self.folders_unreadable)

    @property
    def identical(self) -> bool:
        return self.files_in_archive > 0 and self.complete and self.differences == 0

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
        self.pending = set(ledger)                       # archived names not met in the folder yet
        self.dirs = set(dirs)
        self.pending_dirs = set(dirs)
        # An archive made before K2 records neither modified times nor empty folders: an empty folder in the tree
        # then says nothing about a difference.
        first = next(iter(ledger.values()), {})
        self.knows_dirs = bool(dirs) or "mtime_ns" in first
        tops = _tops(ledger, dirs)
        self.top_names = set(tops)
        self.inside = layout == INSIDE
        self.prefix = next(iter(tops)) + "/" if self.inside else ""
        self.pending_dirs.discard(self.prefix.rstrip("/"))       # the archived folder itself is the one given
        self.total_bytes = sum(meta["size"] for meta in ledger.values())
        self.bytes_done = 0
        self.files_done = 0
        self._last_tick = 0.0
        # Found in the folder under no archived name, held until the end (see `_HELD`): archive name -> path.
        self._held: dict[str, str] = {}
        self._held_dirs: set[str] = set()
        self._overflowed = False
        self._links: dict[str, tuple[int, int] | None] = {}      # link's name as an archive name -> its identity
        self._accounted: set[str] = set()                        # links the archive has files behind
        self._blocked: set[str] = set()                          # folders that could not be opened
        self._dir_states: dict[tuple[str, ...], str] = {}
        self._root_real: str | None = None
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
    def _scope(self) -> dict[tuple[int, int] | str, str] | None:
        """``PARENT`` only: which of the folder's own entries are the archived things. Asked of the file system, by
        looking each archived top name up: an entry is one of them when it is the same file, however it is spelled."""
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
        return scope.get(ident) if ident is not None else None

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
                continue
            if rel:
                self.pending_dirs.discard(name)
                if (not entries and self.knows_dirs and name not in self.dirs
                        and name not in self.top_names):
                    self._hold_dir(name)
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

    def file(self, name: str, path: str) -> None:
        self.check()
        meta = self.ledger.get(name)
        if meta is not None and name in self.pending:
            self.pending.discard(name)
            self.match(name, path, meta)
        elif len(self._held) < _HELD:
            self._held[name] = path
        else:
            self._overflowed = True
            self.extra(name, path)

    def _hold_dir(self, name: str) -> None:
        if len(self._held_dirs) < _HELD:
            self._held_dirs.add(name)
        else:
            self.emit(CompareEntry(name + "/", EXTRA, is_dir=True))

    def extra(self, name: str, path: str) -> None:
        try:
            size = os.stat(path).st_size
        except OSError:
            size = None
        self.emit(CompareEntry(name, EXTRA, folder_size=size))

    # -- one file --------------------------------------------------------------------------------------------------
    def match(self, name: str, path: str, meta: dict, spelled: bool = False) -> None:
        """Compare the file at ``path`` with the archive's record of ``name``."""
        want = meta["size"]
        self.files_done += 1
        try:
            fh, how = _open(path)
        except FileNotFoundError:
            self._advance(want)
            self.emit(CompareEntry(name, MISSING, want))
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
                self.emit(CompareEntry(name, CHANGED, want, st.st_size, self._newer(meta, st), "different size"))
            else:
                self.emit(CompareEntry(name, UNREADABLE, want, detail=_why_unreadable(exc)))
            return
        try:
            with fh:
                before = os.fstat(fh.fileno())           # of the handle being read, not of the name
                if before.st_size != want:
                    self._advance(want)
                    self.emit(CompareEntry(name, CHANGED, want, before.st_size, self._newer(meta, before),
                                           "different size"))
                    return
                digest, read = self._digest(fh, want)
                after = os.fstat(fh.fileno())
            moved = (read != before.st_size or after.st_size != before.st_size
                     or after.st_mtime_ns != before.st_mtime_ns)
            if not moved and how == sharedread.BUSY:
                # Somebody had it open for writing, so writers could not be denied: one read proves nothing. Read
                # it again, as the archiver does, and take the two reads' word only when they agree.
                with open(path, "rb") as again:
                    second, _read = self._digest(again, 0)
                    last = os.fstat(again.fileno())
                moved = (second != digest or last.st_size != before.st_size
                         or last.st_mtime_ns != before.st_mtime_ns)
        except OSError as exc:
            self.emit(CompareEntry(name, UNREADABLE, want, detail=_why_unreadable(exc)))
            return
        if moved:
            self.emit(CompareEntry(name, UNREADABLE, want,
                                   detail="changed while it was being read, so it was not compared"))
        elif digest == meta["sha256"]:
            if spelled:
                self.result.case_only += 1
            self.emit(CompareEntry(name, SAME, want, want))
        else:
            self.emit(CompareEntry(name, CHANGED, want, before.st_size, self._newer(meta, before),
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

    # -- after the walk: archived names not met letter for letter -------------------------------------------------
    def _account(self, st: os.stat_result, name: str) -> None:
        """A link the archive has files behind: it is not something the archive knows nothing about."""
        ident = _identity(st)
        for link, link_ident in self._links.items():
            if link == name or (ident is not None and ident == link_ident):
                self._accounted.add(link)

    def _dir_state(self, parts: tuple[str, ...]) -> str:
        """What the folders ``parts`` (under the root, as the archive spells them) are: "ok" when every one is a real
        folder, else "absent", "link" or "blocked" for the first that is not. Each folder is asked about once."""
        here = self.root
        for depth in range(1, len(parts) + 1):
            prefix = parts[:depth]
            here = os.path.join(here, parts[depth - 1])
            state = self._dir_states.get(prefix)
            if state is None:
                try:
                    st = os.lstat(here)
                except (FileNotFoundError, NotADirectoryError):
                    state = "absent"
                except OSError:
                    state = "blocked"
                else:
                    if _is_link(st):
                        state = "link"
                        self._account(st, self.prefix + "/".join(prefix))
                    else:
                        state = "ok" if _stat.S_ISDIR(st.st_mode) else "absent"
                self._dir_states[prefix] = state
            if state != "ok":
                return state
        return "ok"

    def _real_name(self, path: str) -> str | None:
        """The archive name of what is really at ``path``, as the folder itself spells it; None when that cannot be
        told. Only called for a path with no link in it, so the only thing this changes is the spelling."""
        try:
            if self._root_real is None:
                self._root_real = os.path.realpath(self.root)
            real = os.path.realpath(path)
        except OSError:
            return None
        head = self._root_real.rstrip("\\/") + os.sep
        if not real.startswith(head):
            return None
        first, sep, rest = real[len(head):].replace(os.sep, "/").partition("/")
        return self.prefix + self._respelled.get(first, first) + sep + rest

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
        """An archived name the walk did not meet letter for letter: missing, or in the folder under a spelling the
        file system calls the same name, or somewhere that was not compared. The file system is asked; nothing is
        worked out from the letters."""
        want = meta["size"]
        parts = _parts(name, 1 if self.inside else 0)
        if parts is None:
            return self._unmet(CompareEntry(name, MISSING, want))
        state = self._dir_state(parts[:-1])
        if state == "absent":
            return self._unmet(CompareEntry(name, MISSING, want))
        if state == "link":
            return self._unmet(CompareEntry(
                name, UNREADABLE, want, detail="behind a link to another place, and links are not followed"))
        if state == "blocked" or self._behind(name, self._blocked):
            return self._unmet(CompareEntry(name, UNREADABLE, want, detail="its folder could not be opened"))
        path = os.path.join(self.root, *parts)
        try:
            st = os.lstat(path)
        except (FileNotFoundError, NotADirectoryError):
            return self._unmet(CompareEntry(name, MISSING, want))
        except OSError as exc:
            return self._unmet(CompareEntry(name, UNREADABLE, want, detail=_why_unreadable(exc)))
        if _is_link(st):
            self._account(st, name)
            return self._unmet(CompareEntry(
                name, UNREADABLE, want, detail="it is a link to another place, and links are not followed"))
        if not _stat.S_ISREG(st.st_mode):
            return self._unmet(CompareEntry(name, MISSING, want))
        real = self._real_name(path)
        if real is None or self._behind(real, self._blocked):
            return self._unmet(CompareEntry(
                name, UNREADABLE, want,
                detail="its folder could not be opened" if real else "its real name in the folder could not be read"))
        if real == name:
            return self.match(name, path, meta)          # it appeared after the folder was walked
        if real in self.ledger:
            # The file there is another archived name's file (already compared as that one): `README.TXT` in a
            # ledger that also holds `Readme.txt`, in a folder that can only hold one of them.
            return self._unmet(CompareEntry(name, MISSING, want))
        held = self._held.get(real)
        if held is not None:
            try:
                same_file = os.path.samestat(os.stat(held), os.stat(path))
            except OSError:
                same_file = False
            if not same_file:
                return self._unmet(CompareEntry(name, UNREADABLE, want,
                                                detail="it could not be told which file in the folder this is"))
            del self._held[real]                         # not "only in the folder" after all
            return self.match(name, held, meta, spelled=True)
        if self._overflowed:
            return self.match(name, path, meta, spelled=True)    # already reported as only in the folder; see _HELD
        # In the folder, but somewhere the walk did not go, so what else is there was not looked at either.
        return self._unmet(CompareEntry(name, UNREADABLE, want,
                                        detail="it is in a part of the folder that was not compared"))

    def _unmet(self, entry: CompareEntry) -> None:
        self.files_done += 1
        self.bytes_done += entry.archive_size or 0
        self.emit(entry)

    def settle(self) -> None:
        if self.pending:
            for name, meta in self.ledger.items():       # the archive's own order
                if name in self.pending:
                    self.check()
                    self._settle(name, meta)
        for name in sorted(self.pending_dirs):
            parts = _parts(name, 1 if self.inside else 0)
            state = self._dir_state(parts) if parts else "absent"
            if state == "absent":
                self.emit(CompareEntry(name + "/", MISSING, is_dir=True))
            elif state == "ok":
                # It is there under another spelling: if the walk found that one empty and new, it is this one.
                real = self._real_name(os.path.join(self.root, *parts))
                if real is not None:
                    self._held_dirs.discard(real)
        for name in sorted(self._held_dirs):
            self.emit(CompareEntry(name + "/", EXTRA, is_dir=True))
        for name, path in self._held.items():
            self.extra(name, path)
        for name in self._links:
            if name not in self._accounted:
                self.emit(CompareEntry(
                    name, LINK,
                    detail="a link to another place. Links are not followed, so what it leads to was not compared"))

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
                         f"holds nothing for {'this one' if r.extra_links == 1 else 'these'}.")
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
    :class:`AmbiguousFolderError` when it cannot tell which folder was archived.
    """
    t0 = time.monotonic()
    validate_ledger_entries(ledger)
    if not ledger:
        # "All 0 files match" would be true and worthless: nothing was compared, so nothing is called identical.
        raise ValueError("this archive lists no files, so there is nothing to compare a folder with")
    dirs = [d for d in dirs if isinstance(d, str)] if isinstance(dirs, (list, tuple)) else []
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
    run.write_notes()
    run.bytes_done = run.total_bytes
    run.tick(final=True)
    run.result.elapsed_s = time.monotonic() - t0
    return run.result
