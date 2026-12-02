"""I5: the Explorer right-click menu, Windows 10 path - per-user registry verbs, no admin.

The menu is ONE cascading entry, "ExtremeCompressor", with a submenu (the shape PeaZip and 7-Zip
have). Up to 0.1.5 it was a single flat "Compress with ExtremeCompressor" verb.

Writes under ``HKEY_CURRENT_USER\\Software\\Classes``:

* ``*\\shell\\ExtremeCompressor`` and ``Directory\\shell\\ExtremeCompressor``: on every file and
  folder, a submenu with "Compress…" and "Compress to an .excmp here";
* ``SystemFileAssociations\\.<ext>\\shell\\ExtremeCompressor`` for every archive type the app opens
  (:data:`ARCHIVE_EXTENSIONS`): the same key name, so it takes the place of the plain one on those
  files, with "Extract here", "Extract to a new folder", "Extract…", "Test archive", "Open as
  archive" (and, on ``.excmp`` only, "Compare with a folder…") above the two compress entries. This
  key is read whatever program owns the file type, so no other program's default is taken;
* the ``ExtremeCompressor.Archive`` ProgID and ``.excmp`` pointing at it: a double-click opens the
  archive in the app. Only when no other program already owns ``.excmp``.

**How the submenu is made.** The classic per-user way: the verb key carries ``MUIVerb`` (its
caption), ``Icon`` and an EMPTY ``SubCommands`` value, and its entries are ordinary verbs in a
``shell`` key nested under it (shown in key-name order, hence the numbers). The other way, a
"CommandStore", lives under HKEY_LOCAL_MACHINE and needs an administrator.

Each entry is a **thin launcher** (the NanaZip shape, docs/research/14): it runs
``<program> <action> "%1"`` and nothing else. No shell extension DLL is loaded into Explorer, so
nothing here can crash it - and so a caption cannot name the file that was clicked. The Windows 11
top-level menu needs a signed sparse MSIX and is out of scope until code signing (E4); the entry
still appears under "Show more options" there.

**What this module will not do.** It writes only the keys named below, it removes only those (and
the keys the older flat menu wrote, :data:`_LEGACY`), and it leaves a ``.excmp`` association alone
if some other program already owns it. ``root`` is a parameter so the tests can write under a
throwaway key: a test must never edit the real shell.
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from .intake import ACTIONS

CLASSES_ROOT = r"Software\Classes"
#: The cascade's key name. The SAME name under ``*`` and under an archive type, on purpose: Explorer
#: keeps the first verb of a name it meets (the file type comes before ``*``), so an archive shows
#: one "ExtremeCompressor" entry, not two.
MENU = "ExtremeCompressor"
MENU_LABEL = "ExtremeCompressor"
PROGID = "ExtremeCompressor.Archive"
EXTENSION = ".excmp"
BY_TYPE = "SystemFileAssociations"

#: What 7-Zip opens besides our own format (``engine.extract_any``). Deliberately not the containers
#: people do not think of as archives (.docx, .jar, .apk, .chm): "Extract here" on a Word file is
#: noise. Some of these need a full 7-Zip (``tools._FULL_7ZIP_ONLY``); the app says so in plain words.
FOREIGN_EXTENSIONS = (
    ".zip", ".7z", ".rar", ".tar", ".gz", ".tgz", ".bz2", ".tbz2", ".xz", ".txz", ".zst", ".tzst",
    ".lzma", ".iso", ".cab", ".wim", ".swm", ".esd", ".arj", ".lzh", ".lha", ".cpio", ".rpm", ".deb",
    ".msi", ".vhd", ".vhdx", ".z", ".dmg")
ARCHIVE_EXTENSIONS = (EXTENSION, *FOREIGN_EXTENSIONS)

_SEPARATOR_BEFORE = 0x20            # ECF_SEPARATORBEFORE, in a verb's ``CommandFlags``

#: (key name under the cascade's ``shell``, caption, action). The key names sort in the order shown.
_ARCHIVE_ITEMS = (
    ("10ExtractHere", "Extract here", "extract-here"),
    ("20ExtractToFolder", "Extract to a new folder", "extract-to-folder"),
    ("30Extract", "Extract…", "extract"),
    ("40Test", "Test archive", "test"),
    ("50Open", "Open as archive", "open"),
)
_COMPARE_ITEM = ("60Compare", "Compare with a folder…", "compare")
_COMPRESS_ITEMS = (
    ("70Compress", "Compress…", "compress"),
    ("80CompressHere", "Compress to an .excmp here", "compress-here"),
)
_PLAIN_PARENTS = (r"*\shell", r"Directory\shell")

#: What 0.1.5 and earlier wrote and this version does not: ``(key, the values it set)``. ``install``
#: takes them away (an updated app must not show the old flat entry beside the new submenu), and so
#: does ``uninstall``.
_LEGACY = (
    (r"*\shell\ExtremeCompressor.Compress", ("MUIVerb", "Icon")),
    (r"*\shell\ExtremeCompressor.Compress\command", ("",)),
    (r"Directory\shell\ExtremeCompressor.Compress", ("MUIVerb", "Icon")),
    (r"Directory\shell\ExtremeCompressor.Compress\command", ("",)),
    (rf"{PROGID}\shell\ExtractHere", ("MUIVerb", "Icon")),
    (rf"{PROGID}\shell\ExtractHere\command", ("",)),
    (rf"{PROGID}\shell\Verify", ("MUIVerb", "Icon")),
    (rf"{PROGID}\shell\Verify\command", ("",)),
)


def repo_root() -> Path:
    return Path(__file__).resolve().parent.parent


def default_launcher() -> list[str]:
    """The program the verbs start: the frozen exe, or this interpreter running ``run_gui.py``.

    A source checkout cannot use ``python -m gui``: Explorer starts the verb in the selected
    file's folder, where ``gui`` is not importable.

    Frozen, the verbs must run the WINDOW (``ExtremeCompressor.exe``) even when the console tool
    (``excmp.exe``) is what runs ``shell install`` - the installer does exactly that - because the
    console build would flash a console and never open the window. The window is looked for next to
    whatever is running; if it is not there, what is running is the best that can be done.
    """
    if getattr(sys, "frozen", False):
        window = Path(sys.executable).with_name("ExtremeCompressor.exe")
        return [str(window if window.is_file() else Path(sys.executable))]
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    return [str(pythonw if pythonw.is_file() else exe), str(repo_root() / "run_gui.py")]


def command_line(action: str, prefix: Sequence[str]) -> str:
    """``"<prefix...>" <action> "%1"``, refusing anything that cannot be quoted safely."""
    if action not in ACTIONS:
        raise ValueError(f"unknown action {action!r}")
    if not prefix:
        raise ValueError("no program to run")
    for part in prefix:
        if not _safe_launcher_part(part):
            raise ValueError(f"cannot register {part!r}: it must be a full path (a drive or UNC "
                             "path) with no quote, percent sign, control character or trailing "
                             "backslash")
    return " ".join(f'"{p}"' for p in prefix) + f' {action} "%1"'


_DRIVE_OR_UNC = re.compile(r"^(?:[A-Za-z]:\\|\\\\)")


def _safe_launcher_part(part) -> bool:
    """What the shell does to a command template: it substitutes ``%1``, ``%*``, ``%L`` and friends
    ANYWHERE in it (so a ``%`` in the program path rewrites the program), a backslash before the
    closing quote makes the quote literal, and a rooted path with no drive means a different thing
    to the shell than to Python 3.12's ``ntpath.isabs``."""
    return (isinstance(part, str) and bool(part) and _DRIVE_OR_UNC.match(part) is not None
            and '"' not in part and "%" not in part and not part.endswith("\\")
            and not any(ord(c) < 32 for c in part))


@dataclass(frozen=True)
class _Entry:
    key: str                       # relative to the root
    values: tuple[tuple[str, str | int], ...] = ()     # a str is REG_SZ, an int REG_DWORD
    action: str | None = None      # the command under ``<key>\command``


def _cascade(parent: str, icon: str, *, archive: bool, compare: bool = False) -> list[_Entry]:
    """The submenu under ``<parent>\\ExtremeCompressor``: the key that opens it, then a verb per entry."""
    base = rf"{parent}\{MENU}"
    out = [_Entry(base, (("MUIVerb", MENU_LABEL), ("Icon", icon), ("SubCommands", "")))]
    items = (list(_ARCHIVE_ITEMS) + ([_COMPARE_ITEM] if compare else [])) if archive else []
    for n, (name, label, action) in enumerate(items + list(_COMPRESS_ITEMS)):
        values: tuple[tuple[str, str | int], ...] = (("MUIVerb", label),)
        if archive and n == len(items):              # a line between "this archive" and "compress it"
            values += (("CommandFlags", _SEPARATOR_BEFORE),)
        out.append(_Entry(rf"{base}\shell\{name}", values, action))
    return out


def _type_entries(icon: str, extensions: Sequence[str]) -> list[_Entry]:
    """The archive submenu, once per file type. Every type gets the ``.excmp`` shape when the point
    is to REMOVE (a superset: taking away a key that is not there is not an error)."""
    out: list[_Entry] = []
    for ext in extensions:
        out += _cascade(rf"{BY_TYPE}\{ext}\shell", icon, archive=True, compare=ext.lower() == EXTENSION)
    return out


def _entries(prefix: Sequence[str]) -> list[_Entry]:
    icon = f'"{prefix[0]}",0'
    out: list[_Entry] = []
    for parent in _PLAIN_PARENTS:
        out += _cascade(parent, icon, archive=False)
    out += _type_entries(icon, ARCHIVE_EXTENSIONS)
    out += [
        _Entry(PROGID, (("", "ExtremeCompressor archive"),)),
        _Entry(rf"{PROGID}\DefaultIcon", (("", icon),)),
        _Entry(rf"{PROGID}\shell", (("", "open"),)),
        _Entry(rf"{PROGID}\shell\open", (("MUIVerb", "Extract with ExtremeCompressor"),
                                         ("Icon", icon)), "extract"),
    ]
    return out


def menu_layout() -> dict[str, list[str]]:
    """The captions, top to bottom, for each kind of thing that can be right-clicked. For the
    documentation, the CLI's summary and the tests: one place says what the menu holds."""
    plain = [label for _, label, _ in _COMPRESS_ITEMS]
    foreign = [label for _, label, _ in _ARCHIVE_ITEMS]
    return {"file or folder": plain,
            "archive": foreign + plain,
            EXTENSION: foreign + [_COMPARE_ITEM[1]] + plain}


# -- registry plumbing (winreg is imported lazily: this module loads anywhere) ----------------

def _winreg():
    import winreg
    return winreg


def _delete_tree(hive, path: str) -> bool:
    """Delete ``path`` and everything under it. False if it was not there."""
    wr = _winreg()
    try:
        key = wr.OpenKey(hive, path, 0, wr.KEY_ALL_ACCESS)
    except FileNotFoundError:
        return False
    with key:
        while True:
            try:
                sub = wr.EnumKey(key, 0)
            except OSError:
                break
            _delete_tree(hive, rf"{path}\{sub}")
    wr.DeleteKey(hive, path)
    return True


def _set(hive, path: str, values) -> None:
    wr = _winreg()
    with wr.CreateKeyEx(hive, path, 0, wr.KEY_WRITE) as key:
        for name, value in values:
            wr.SetValueEx(key, name, 0, wr.REG_DWORD if isinstance(value, int) else wr.REG_SZ, value)


def _get_raw(hive, path: str, name: str = ""):
    """``(value, registry type)``, or ``None`` if the key or the value does not exist. A value of
    another type is NOT absent: a foreign ``.excmp`` default stored as REG_EXPAND_SZ is somebody's."""
    wr = _winreg()
    try:
        with wr.OpenKey(hive, path) as key:
            return wr.QueryValueEx(key, name)
    except FileNotFoundError:
        return None


def _get(hive, path: str, name: str = "") -> str | None:
    raw = _get_raw(hive, path, name)
    return raw[0] if raw is not None and raw[1] == _winreg().REG_SZ else None


def _prune(hive, path: str, value_names=()) -> bool:
    """Delete the named values from ``path``, then the key itself if nothing else is left in it.
    Returns True if the key was deleted. What somebody else added to a key of ours stays."""
    wr = _winreg()
    try:
        with wr.OpenKey(hive, path, 0, wr.KEY_ALL_ACCESS) as key:
            for name in value_names:
                try:
                    wr.DeleteValue(key, name)
                except FileNotFoundError:
                    pass
            n_subkeys, n_values, _ = wr.QueryInfoKey(key)
    except FileNotFoundError:
        return False
    if n_subkeys == 0 and n_values == 0:
        wr.DeleteKey(hive, path)
        return True
    return False


def _parts(entries) -> list[tuple[str, tuple[str, ...]]]:
    """``(key, the value names install sets in it)`` for every key the entries make."""
    parts: list[tuple[str, tuple[str, ...]]] = []
    for e in entries:
        parts.append((e.key, tuple(n for n, _ in e.values)))
        if e.action:
            parts.append((rf"{e.key}\command", ("",)))
    return parts


def _remove(hive, root: str, parts) -> list[str]:
    """Take ``parts`` away, deepest first: every named value is deleted, and a key goes only when
    nothing else is left in it. Then the keys in between, when they are empty."""
    removed: list[str] = []
    for key, names in sorted(parts, key=lambda kv: kv[0].count("\\"), reverse=True):
        if _prune(hive, rf"{root}\{key}", names):
            removed.append(key)
    _prune_empty_parents(hive, root, [k for k, _ in parts])
    return removed


def _subkeys(hive, path: str) -> list[str]:
    wr = _winreg()
    try:
        with wr.OpenKey(hive, path) as key:
            return [wr.EnumKey(key, i) for i in range(wr.QueryInfoKey(key)[0])]
    except FileNotFoundError:
        return []


def _other_types_with_our_menu(hive, root: str) -> list[str]:
    """File types that carry our submenu and are not in :data:`ARCHIVE_EXTENSIONS`: a version whose
    list was longer wrote them, and they are ours to take away."""
    known = {e.lower() for e in ARCHIVE_EXTENSIONS}
    # "Ours" is a key of our name that carries OUR caption. Another program's key that merely has
    # the same name, under a type we never listed, keeps every value and verb it has.
    return [ext for ext in _subkeys(hive, rf"{root}\{BY_TYPE}")
            if ext.lower() not in known
            and _get(hive, rf"{root}\{BY_TYPE}\{ext}\shell\{MENU}", "MUIVerb") == MENU_LABEL]


def install(prefix: Sequence[str] | None = None, *, root: str = CLASSES_ROOT,
            associate: bool = True, check_exists: bool = True) -> list[str]:
    """Write the menu. Returns the keys written. Idempotent, and it repairs: every value is written
    again, and what an older version left (the flat verbs, a file type no longer in the list) goes.

    ``check_exists`` refuses a launcher that is not on disk: a menu entry that opens nothing is
    worse than none. (The tests turn it off to register imaginary paths under a throwaway root.)
    """
    wr = _winreg()
    prefix = list(prefix) if prefix is not None else default_launcher()
    command_line("compress", prefix)                      # validates the prefix before any write
    if check_exists:
        for part in prefix:
            if not os.path.isfile(part):
                raise FileNotFoundError(part)
    hive = wr.HKEY_CURRENT_USER
    _remove(hive, root, list(_LEGACY) + _parts(_type_entries("", _other_types_with_our_menu(hive, root))))
    written: list[str] = []
    for entry in _entries(prefix):
        path = rf"{root}\{entry.key}"
        _set(hive, path, entry.values)
        written.append(entry.key)
        if entry.action:
            _set(hive, rf"{path}\command", (("", command_line(entry.action, prefix)),))
            written.append(rf"{entry.key}\command")
    if associate:
        current = _get_raw(hive, rf"{root}\{EXTENSION}")
        # Free if there is no default value at all, or it is already ours (a REG_SZ). A default
        # of ANY other type is somebody else's association and is left alone.
        if current is None or current == (PROGID, wr.REG_SZ) or current == ("", wr.REG_SZ):
            _set(hive, rf"{root}\{EXTENSION}", (("", PROGID),))
            written.append(EXTENSION)
    return written


def repair(prefix: Sequence[str] | None = None, *, root: str = CLASSES_ROOT,
           check_exists: bool = True) -> list[str] | None:
    """Bring a menu that is ALREADY there up to date (the installer runs this on every update).
    ``None``, and nothing written, when this user has no menu of ours: an update must not add what
    the person never asked for, or took away. ``.excmp`` is claimed only if it was ours before.

    "A menu of ours" is an ENTRY: some part of the cascading "ExtremeCompressor" entry, complete
    with the values that make it one, or the flat "Compress with ExtremeCompressor" verb of 0.1.5
    still running our command. The file type (``ExtremeCompressor.Archive``), with or without the
    verbs 0.1.5 hung under it, is not a menu: left behind by a manual clean-up, it used to make
    the next update write every key."""
    wr = _winreg()
    st = status(prefix, root=root)
    entry = [key for key in st.found if key != PROGID and not key.startswith(PROGID + "\\")]
    if not entry and not _an_old_compress_verb_is_ours(wr.HKEY_CURRENT_USER, root):
        return None
    ours = _get_raw(wr.HKEY_CURRENT_USER, rf"{root}\{EXTENSION}") == (PROGID, wr.REG_SZ)
    return install(prefix, root=root, associate=ours, check_exists=check_exists)


def _an_old_compress_verb_is_ours(hive, root: str) -> bool:
    """Is the flat "Compress with ExtremeCompressor" verb of 0.1.5 there, and does it still run OUR
    command (``"<program>" compress "%1"``)? That verb IS the old menu. What 0.1.5 hung under the
    file type ("Extract here", "Verify archive") is not: a person who deleted the Compress verbs by
    hand has removed the menu, and an update must not write it back onto every file."""
    for key, _values in _LEGACY:
        if key.endswith(r"\ExtremeCompressor.Compress"):
            command = _get(hive, rf"{root}\{key}\command")
            if command and command.startswith('"') and command.endswith(' compress "%1"'):
                return True
    return False


def uninstall(*, root: str = CLASSES_ROOT) -> list[str]:
    """Remove what :func:`install` wrote (this version's submenu and the older flat verbs), and only
    that. Returns what was removed.

    Value by value and key by key, deepest first: every value :func:`install` set is deleted, and
    a key goes only when nothing else is left in it. A subkey or value that a user or another tool
    added under one of our keys survives, and so does the key that holds it."""
    wr = _winreg()
    hive = wr.HKEY_CURRENT_USER
    entries = _entries([r"C:\x\ec.exe"])                  # the shape is all that matters here
    entries += _type_entries("", _other_types_with_our_menu(hive, root))
    removed = _remove(hive, root, _parts(entries) + list(_LEGACY))
    path = rf"{root}\{EXTENSION}"
    if _get_raw(hive, path) == (PROGID, wr.REG_SZ):
        with wr.OpenKey(hive, path, 0, wr.KEY_ALL_ACCESS) as key:
            wr.DeleteValue(key, "")
        removed.append(EXTENSION)
        _prune(hive, path)                                # the key too, unless it holds something else
    return removed


def _prune_empty_parents(hive, root: str, keys) -> None:
    """``install`` creates the keys between the root and its own (``*\\shell``, ``Directory``): take
    them away again when nothing else lives there, so a clean machine ends up exactly as it began."""
    parents: set[str] = set()
    for key in keys:
        parts = key.split("\\")
        for i in range(1, len(parts)):
            parents.add("\\".join(parts[:i]))
    for parent in sorted(parents, key=lambda p: p.count("\\"), reverse=True):
        _prune(hive, rf"{root}\{parent}")


@dataclass(frozen=True)
class Status:
    installed: bool                 # every entry is there, with every value it needs
    stale: bool                     # ...but at least one runs (or shows the icon of) another program
    missing: list[str] = field(default_factory=list)
    found: list[str] = field(default_factory=list)
    #: Keys of the flat menu 0.1.5 and earlier wrote, still present: the entry would show twice.
    legacy: list[str] = field(default_factory=list)


def status(prefix: Sequence[str] | None = None, *, root: str = CLASSES_ROOT) -> Status:
    """Which entries exist, and whether they run the program ``prefix`` names. Every key AND value
    :func:`install` writes counts: a submenu whose ``SubCommands`` value is gone does not open, and
    a menu with its icon key deleted is half installed. An entry that points elsewhere is reported
    stale even when something else is also missing."""
    wr = _winreg()
    hive = wr.HKEY_CURRENT_USER
    prefix = list(prefix) if prefix is not None else default_launcher()
    missing, found, stale = [], [], False
    for e in _entries(prefix):
        path = rf"{root}\{e.key}"
        command = _get(hive, rf"{path}\command") if e.action else None
        present = _key_exists(hive, path) and (not e.action or command is not None)
        broken = False
        for name, want in e.values if present else ():
            have = _get_raw(hive, path, name)
            if have == (want, wr.REG_DWORD if isinstance(want, int) else wr.REG_SZ):
                continue
            if have is not None and _names_the_program(e, name):
                stale = True                              # there, and naming another copy's file
            else:
                broken = True
        if not present or broken:
            missing.append(e.key)
            continue
        found.append(e.key)
        if e.action and command != command_line(e.action, prefix):
            stale = True
    legacy = [key for key, _ in _LEGACY
              if not key.endswith(r"\command") and _key_exists(hive, rf"{root}\{key}")]
    return Status(installed=not missing, stale=stale, missing=missing, found=found, legacy=legacy)


def _names_the_program(entry: _Entry, value_name: str) -> bool:
    """Is this value the program's path (an icon)? A difference there means "another copy of the
    app", which Repair fixes and which is not "broken"."""
    return value_name == "Icon" or entry.key.endswith(r"\DefaultIcon")


def _key_exists(hive, path: str) -> bool:
    try:
        _winreg().CloseKey(_winreg().OpenKey(hive, path))
        return True
    except FileNotFoundError:
        return False
