"""The Explorer menu as ONE cascading "ExtremeCompressor" entry with a submenu (the PeaZip shape).

Up to 0.1.5 the menu was one flat verb, "Compress with ExtremeCompressor", plus two flat verbs on
``.excmp``. These tests pin the registry shape of the submenu, the upgrade from the flat menu, and
that removing it leaves nothing behind.

**No test here touches the registry.** ``excmp.shellmenu`` is given an in-memory registry
(``tests/fake_registry.py``), so a run that is killed half way cannot leave a key behind. Set
``EXCMP_REAL_REGISTRY_TESTS=1`` to run every test a second time against the real ``winreg``, under a
throwaway ``HKCU\\Software\\ExtremeCompressorTests\\<uuid>`` key (never the real ``Software\\Classes``):
that is what checks the fake against Windows.

What this proves is the keys and values: no test here can click in a real Explorer, so "Windows
draws it as a submenu" rests on the documented classic shape (``MUIVerb`` + an empty
``SubCommands`` + a nested ``shell`` key), not on an observation.
"""

from __future__ import annotations

import os
import sys
import uuid

import pytest
from fake_registry import FakeRegistry

from excmp import intake as I
from excmp import shellmenu as S

REAL_TOO = os.environ.get("EXCMP_REAL_REGISTRY_TESTS") == "1" and sys.platform == "win32"
windows_only = pytest.mark.skipif(sys.platform != "win32", reason="the command line refuses elsewhere")

PREFIX = [r"C:\Program Files\Extreme Compressor\ExtremeCompressor.exe"]
OLD_PREFIX = [r"C:\Old Place\ExtremeCompressor.exe"]
ICON = f'"{PREFIX[0]}",0'
FILES = r"*\shell\ExtremeCompressor"
FOLDERS = r"Directory\shell\ExtremeCompressor"


def by_type(ext: str) -> str:
    return rf"SystemFileAssociations\{ext}\shell\ExtremeCompressor"


@pytest.fixture(params=["fake", "real"] if REAL_TOO else ["fake"])
def root(request, monkeypatch):
    """The key that stands for ``Software\\Classes``. In memory unless the real run was asked for."""
    if request.param == "fake":
        fake = FakeRegistry()
        monkeypatch.setattr(S, "_winreg", lambda: fake)
        yield S.CLASSES_ROOT                             # the real name: nothing real is behind it
        return
    import winreg
    path = rf"Software\ExtremeCompressorTests\{uuid.uuid4().hex}"
    assert not path.lower().startswith(r"software\classes")
    winreg.CloseKey(winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_WRITE))
    yield path
    S._delete_tree(winreg.HKEY_CURRENT_USER, path)
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\ExtremeCompressorTests")
    except OSError:
        pass


def test_the_default_run_cannot_reach_the_real_registry(root, monkeypatch):
    """The guard for this file's first promise. With the fake in place, an install must not make one
    call into the real ``winreg`` module: every function of it is replaced by one that fails."""
    if not isinstance(S._winreg(), FakeRegistry):
        pytest.skip("this is the real-registry run that was asked for")
    if sys.platform == "win32":
        import winreg
        for name in ("OpenKey", "OpenKeyEx", "CreateKey", "CreateKeyEx", "SetValueEx", "DeleteKey", "DeleteValue"):
            monkeypatch.setattr(winreg, name, lambda *a, _n=name, **k: pytest.fail(f"real winreg.{_n} was called"))
    S.install(PREFIX, root=root, check_exists=False)
    assert S.status(PREFIX, root=root).installed
    S.repair(PREFIX, root=root, check_exists=False)
    S.uninstall(root=root)
    assert _tree(root) == {}


def _raw(root, sub, name=""):
    winreg = S._winreg()
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{root}\{sub}") as key:
        return winreg.QueryValueEx(key, name)


def _read(root, sub, name=""):
    return _raw(root, sub, name)[0]


def _exists(root, sub):
    winreg = S._winreg()
    try:
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{root}\{sub}"))
        return True
    except FileNotFoundError:
        return False


def _put(root, sub, name, value):
    winreg = S._winreg()
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, rf"{root}\{sub}", 0, winreg.KEY_WRITE) as key:
        winreg.SetValueEx(key, name, 0, winreg.REG_SZ, value)


def _delete_value(root, sub, name):
    winreg = S._winreg()
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{root}\{sub}", 0, winreg.KEY_ALL_ACCESS) as key:
        winreg.DeleteValue(key, name)


def _tree(root):
    """Every key and (name, value) under the throwaway root, for before/after comparison."""
    winreg = S._winreg()
    out = {}

    def walk(path):
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as key:
            n_sub, n_val, _ = winreg.QueryInfoKey(key)
            out[path[len(root):]] = sorted((winreg.EnumValue(key, i)[0], str(winreg.EnumValue(key, i)[1]))
                                           for i in range(n_val))
            for i in range(n_sub):
                walk(rf"{path}\{winreg.EnumKey(key, i)}")
    try:
        walk(root)
    except FileNotFoundError:
        pass
    if out.get("") == []:
        del out[""]                 # the root stands for Software\Classes, which is always there
    return out


def _submenu(root, cascade):
    """``[(caption, command)]`` in the order Explorer shows them: the nested verbs by key name."""
    winreg = S._winreg()
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{root}\{cascade}\shell") as key:
        names = sorted(winreg.EnumKey(key, i) for i in range(winreg.QueryInfoKey(key)[0]))
    return [(_read(root, rf"{cascade}\shell\{n}", "MUIVerb"), _read(root, rf"{cascade}\shell\{n}\command"))
            for n in names]


def _install_the_old_flat_menu(root, prefix=OLD_PREFIX):
    """Exactly what 0.1.5's ``install`` wrote (copied from that version's ``_entries``)."""
    icon = f'"{prefix[0]}",0'
    cmd = lambda action: f'"{prefix[0]}" {action} "%1"'                    # noqa: E731
    for parent in (r"*\shell", r"Directory\shell"):
        _put(root, rf"{parent}\ExtremeCompressor.Compress", "MUIVerb", "Compress with ExtremeCompressor")
        _put(root, rf"{parent}\ExtremeCompressor.Compress", "Icon", icon)
        _put(root, rf"{parent}\ExtremeCompressor.Compress\command", "", cmd("compress"))
    _put(root, "ExtremeCompressor.Archive", "", "ExtremeCompressor archive")
    _put(root, r"ExtremeCompressor.Archive\DefaultIcon", "", icon)
    _put(root, r"ExtremeCompressor.Archive\shell", "", "open")
    for key, label, action in (("open", "Extract with ExtremeCompressor", "extract"),
                               ("ExtractHere", "Extract here", "extract-here"),
                               ("Verify", "Verify archive", "verify")):
        _put(root, rf"ExtremeCompressor.Archive\shell\{key}", "MUIVerb", label)
        _put(root, rf"ExtremeCompressor.Archive\shell\{key}", "Icon", icon)
        _put(root, rf"ExtremeCompressor.Archive\shell\{key}\command", "", cmd(action))
    _put(root, ".excmp", "", "ExtremeCompressor.Archive")


# -- the shape Windows reads as a submenu ---------------------------------------------------

@pytest.mark.parametrize("cascade", [FILES, FOLDERS, by_type(".zip"), by_type(".excmp")])
def test_the_entry_is_a_cascade_not_a_command(root, cascade):
    """``MUIVerb`` is the caption, an EMPTY ``SubCommands`` says "my entries are in my own shell key",
    and the key has no ``command`` of its own (a key with both shows as a plain entry)."""
    winreg = S._winreg()
    S.install(PREFIX, root=root, check_exists=False)
    assert _read(root, cascade, "MUIVerb") == "ExtremeCompressor"
    assert _raw(root, cascade, "SubCommands") == ("", winreg.REG_SZ)
    assert _read(root, cascade, "Icon") == ICON
    assert not _exists(root, cascade + r"\command")
    assert _exists(root, cascade + r"\shell")


def test_there_is_one_entry_per_place_and_the_old_flat_one_is_not_written(root):
    """ONE cascading entry: the only verb of ours under ``*\\shell`` and ``Directory\\shell``."""
    S.install(PREFIX, root=root, check_exists=False)
    for parent in (r"*\shell", r"Directory\shell", r"SystemFileAssociations\.zip\shell"):
        assert S._subkeys(S._winreg().HKEY_CURRENT_USER, rf"{root}\{parent}") == ["ExtremeCompressor"]


@pytest.mark.parametrize("cascade", [FILES, FOLDERS])
def test_on_any_file_or_folder_the_submenu_compresses(root, cascade):
    S.install(PREFIX, root=root, check_exists=False)
    assert _submenu(root, cascade) == [
        ("Compress…", S.command_line("compress", PREFIX)),
        ("Compress to an .excmp here", S.command_line("compress-here", PREFIX)),
    ]


def test_on_an_archive_the_submenu_extracts_tests_and_opens(root):
    S.install(PREFIX, root=root, check_exists=False)
    assert _submenu(root, by_type(".zip")) == [
        ("Extract here", S.command_line("extract-here", PREFIX)),
        ("Extract to a new folder", S.command_line("extract-to-folder", PREFIX)),
        ("Extract…", S.command_line("extract", PREFIX)),
        ("Test archive", S.command_line("test", PREFIX)),
        ("Open as archive", S.command_line("open", PREFIX)),
        ("Compress…", S.command_line("compress", PREFIX)),
        ("Compress to an .excmp here", S.command_line("compress-here", PREFIX)),
    ]


def test_only_our_own_format_offers_the_folder_comparison(root):
    """A comparison reads the SHA-256 ledger, which only an .excmp has."""
    S.install(PREFIX, root=root, check_exists=False)
    ours = [caption for caption, _ in _submenu(root, by_type(".excmp"))]
    assert ours == ["Extract here", "Extract to a new folder", "Extract…", "Test archive", "Open as archive",
                    "Compare with a folder…", "Compress…", "Compress to an .excmp here"]
    assert ("Compare with a folder…", S.command_line("compare", PREFIX)) in _submenu(root, by_type(".excmp"))
    for ext in S.FOREIGN_EXTENSIONS:
        assert not _exists(root, by_type(ext) + r"\shell\60Compare"), ext


def test_the_layout_the_documentation_quotes_is_the_one_installed(root):
    S.install(PREFIX, root=root, check_exists=False)
    layout = S.menu_layout()
    assert [c for c, _ in _submenu(root, FILES)] == layout["file or folder"]
    assert [c for c, _ in _submenu(root, by_type(".7z"))] == layout["archive"]
    assert [c for c, _ in _submenu(root, by_type(".excmp"))] == layout[".excmp"]


def test_a_line_separates_the_archive_entries_from_the_compress_ones(root):
    winreg = S._winreg()
    S.install(PREFIX, root=root, check_exists=False)
    assert _raw(root, by_type(".zip") + r"\shell\70Compress", "CommandFlags") == (0x20, winreg.REG_DWORD)
    with pytest.raises(FileNotFoundError):                  # no line above the first entry of a short menu
        _raw(root, FILES + r"\shell\70Compress", "CommandFlags")


@pytest.mark.parametrize("ext", [".excmp", ".zip", ".7z", ".rar", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".zst",
                                 ".iso", ".cab", ".wim", ".arj", ".lzh", ".cpio", ".rpm", ".deb", ".msi", ".vhd"])
def test_every_archive_type_the_app_opens_has_the_submenu(root, ext):
    S.install(PREFIX, root=root, check_exists=False)
    assert ext in S.ARCHIVE_EXTENSIONS
    assert _read(root, by_type(ext) + r"\shell\10ExtractHere\command") == S.command_line("extract-here", PREFIX)


def test_every_format_that_needs_the_full_7zip_is_either_listed_or_left_out_on_purpose():
    """``tools._FULL_7ZIP_ONLY`` is the engine's own list of what only a full 7-Zip opens. A type added
    there must be looked at here: in the menu, or named as deliberately absent."""
    from excmp.tools import _FULL_7ZIP_ONLY
    not_what_people_call_archives = {"udf", "chm", "cramfs", "squashfs"}
    listed = {e.lstrip(".") for e in S.FOREIGN_EXTENSIONS}
    assert _FULL_7ZIP_ONLY - listed == not_what_people_call_archives


def test_no_other_programs_default_is_touched(root):
    """The submenu reaches .zip through ``SystemFileAssociations``, which is read whatever program opens
    the type. The type's own key (where the default program lives) is never created or changed."""
    _put(root, ".zip", "", "CompressedFolder")
    _put(root, ".7z", "", "7-Zip.7z")
    S.install(PREFIX, root=root, check_exists=False)
    assert _read(root, ".zip") == "CompressedFolder" and _read(root, ".7z") == "7-Zip.7z"
    assert not _exists(root, ".rar")
    S.uninstall(root=root)
    assert _read(root, ".zip") == "CompressedFolder" and _read(root, ".7z") == "7-Zip.7z"


def test_every_command_runs_the_same_program_with_a_known_action(root):
    S.install(PREFIX, root=root, check_exists=False)
    commands = [vals[0][1] for key, vals in _tree(root).items() if key.endswith(r"\command")]
    assert len(commands) > 100
    for cmd in commands:
        program, action, arg = cmd.rsplit(" ", 2)
        assert program == f'"{PREFIX[0]}"' and action in I.ACTIONS and arg == '"%1"'


def test_a_double_click_on_our_format_still_opens_the_app(root):
    """Today's behaviour, kept: .excmp points at our ProgID and its default verb opens the Restore tab."""
    S.install(PREFIX, root=root, check_exists=False)
    assert _read(root, ".excmp") == "ExtremeCompressor.Archive"
    assert _read(root, r"ExtremeCompressor.Archive\shell") == "open"
    assert _read(root, r"ExtremeCompressor.Archive\shell\open\command") == S.command_line("extract", PREFIX)


# -- install, remove, and remove again ------------------------------------------------------

def test_uninstall_leaves_no_key_behind(root):
    assert _tree(root) == {}
    S.install(PREFIX, root=root, check_exists=False)
    assert len(_tree(root)) > 300
    S.uninstall(root=root)
    assert _tree(root) == {}


def test_install_then_uninstall_restores_a_tree_other_programs_also_use(root):
    _put(root, r"*\shell\SomeoneElse\command", "", "other.exe")
    _put(root, r"SystemFileAssociations\.zip\shell\OtherTool\command", "", "zipper.exe")
    _put(root, r"SystemFileAssociations\.txt\shell\Edit\command", "", "notepad.exe")
    _put(root, ".zip", "", "CompressedFolder")
    before = _tree(root)
    S.install(PREFIX, root=root, check_exists=False)
    assert _tree(root) != before
    S.uninstall(root=root)
    assert _tree(root) == before


def test_uninstall_twice_is_not_an_error(root):
    S.install(PREFIX, root=root, check_exists=False)
    assert S.uninstall(root=root)
    assert S.uninstall(root=root) == []


def test_uninstall_also_removes_a_type_an_earlier_version_listed(root):
    """A version whose list was longer wrote ``.oldfmt``; this one must not leave it behind."""
    S.install(PREFIX, root=root, check_exists=False)
    for name, label, action in (("10ExtractHere", "Extract here", "extract-here"),
                                ("70Compress", "Compress…", "compress")):
        _put(root, by_type(".oldfmt") + rf"\shell\{name}", "MUIVerb", label)
        _put(root, by_type(".oldfmt") + rf"\shell\{name}\command", "", S.command_line(action, PREFIX))
    for name, value in (("MUIVerb", "ExtremeCompressor"), ("Icon", ICON), ("SubCommands", "")):
        _put(root, by_type(".oldfmt"), name, value)
    S.uninstall(root=root)
    assert _tree(root) == {}


def test_install_drops_a_type_an_earlier_version_listed(root):
    _put(root, by_type(".oldfmt"), "MUIVerb", "ExtremeCompressor")
    _put(root, by_type(".oldfmt") + r"\shell\10ExtractHere\command", "", S.command_line("extract-here", OLD_PREFIX))
    S.install(PREFIX, root=root, check_exists=False)
    assert not _exists(root, r"SystemFileAssociations\.oldfmt")


# -- status: half installed, stale, repaired -------------------------------------------------

def test_status_of_a_complete_menu(root):
    S.install(PREFIX, root=root, check_exists=False)
    st = S.status(PREFIX, root=root)
    assert st.installed and not st.stale and st.missing == [] and st.legacy == []


def test_status_of_nothing(root):
    st = S.status(PREFIX, root=root)
    assert not st.installed and st.found == [] and st.legacy == []


@pytest.mark.parametrize("gone", [
    by_type(".zip"),                                        # one type's whole submenu
    FILES + r"\shell\70Compress",                           # one entry
    by_type(".excmp") + r"\shell\60Compare\command",        # one entry's command
    FOLDERS + r"\shell",                                    # the cascade is there, its entries are not
])
def test_status_reports_a_half_installed_submenu_and_install_repairs_it(root, gone):
    winreg = S._winreg()
    S.install(PREFIX, root=root, check_exists=False)
    whole = _tree(root)
    S._delete_tree(winreg.HKEY_CURRENT_USER, rf"{root}\{gone}")
    st = S.status(PREFIX, root=root)
    assert not st.installed and st.missing and st.found
    assert any(m.startswith(gone.removesuffix(r"\command")) for m in st.missing)
    S.install(PREFIX, root=root, check_exists=False)
    assert S.status(PREFIX, root=root).installed
    assert _tree(root) == whole


@pytest.mark.parametrize("value", ["SubCommands", "MUIVerb"])
def test_a_cascade_that_lost_the_value_that_makes_it_a_submenu_is_half_installed(root, value):
    """Without ``SubCommands`` the key is a dead flat entry: every key is there and the menu is broken."""
    S.install(PREFIX, root=root, check_exists=False)
    _delete_value(root, FILES, value)
    st = S.status(PREFIX, root=root)
    assert not st.installed and FILES in st.missing
    S.install(PREFIX, root=root, check_exists=False)
    assert S.status(PREFIX, root=root).installed


def test_a_caption_somebody_changed_is_repaired(root):
    S.install(PREFIX, root=root, check_exists=False)
    _put(root, by_type(".zip") + r"\shell\40Test", "MUIVerb", "Verify archive")
    assert not S.status(PREFIX, root=root).installed
    S.install(PREFIX, root=root, check_exists=False)
    assert _read(root, by_type(".zip") + r"\shell\40Test", "MUIVerb") == "Test archive"


def test_a_submenu_that_runs_another_copy_is_stale_and_install_points_it_here(root):
    S.install(OLD_PREFIX, root=root, check_exists=False)
    st = S.status(PREFIX, root=root)
    assert st.installed and st.stale
    S.install(PREFIX, root=root, check_exists=False)
    st = S.status(PREFIX, root=root)
    assert st.installed and not st.stale
    assert _read(root, FILES, "Icon") == ICON


def test_one_stale_command_among_hundreds_is_noticed(root):
    S.install(PREFIX, root=root, check_exists=False)
    _put(root, by_type(".wim") + r"\shell\50Open\command", "", S.command_line("open", OLD_PREFIX))
    st = S.status(PREFIX, root=root)
    assert st.installed and st.stale


# -- the upgrade from the flat menu ------------------------------------------------------------

def test_status_sees_the_old_flat_menu_as_old_not_as_installed(root):
    _install_the_old_flat_menu(root)
    st = S.status(PREFIX, root=root)
    assert not st.installed
    assert st.legacy == [r"*\shell\ExtremeCompressor.Compress", r"Directory\shell\ExtremeCompressor.Compress",
                         r"ExtremeCompressor.Archive\shell\ExtractHere", r"ExtremeCompressor.Archive\shell\Verify"]


def test_install_over_the_old_flat_menu_leaves_exactly_the_new_one(root):
    """The app update runs the installer, which runs ``shell install``: afterwards the menu is the
    submenu, with no second "Compress with ExtremeCompressor" entry and no flat verbs on .excmp."""
    S.install(PREFIX, root=root, check_exists=False)
    fresh = _tree(root)
    S.uninstall(root=root)
    assert _tree(root) == {}
    _install_the_old_flat_menu(root)
    S.install(PREFIX, root=root, check_exists=False)
    assert _tree(root) == fresh
    st = S.status(PREFIX, root=root)
    assert st.installed and not st.stale and st.legacy == []
    assert not _exists(root, r"*\shell\ExtremeCompressor.Compress")
    assert not _exists(root, r"ExtremeCompressor.Archive\shell\ExtractHere")
    assert not _exists(root, r"ExtremeCompressor.Archive\shell\Verify")


def test_the_upgrade_keeps_what_somebody_added_to_the_old_entry(root):
    _install_the_old_flat_menu(root)
    _put(root, r"*\shell\ExtremeCompressor.Compress\UserSub", "", "mine")
    S.install(PREFIX, root=root, check_exists=False)
    assert _read(root, r"*\shell\ExtremeCompressor.Compress\UserSub") == "mine"
    with pytest.raises(FileNotFoundError):                  # ...while our caption is gone, so it is no entry
        _raw(root, r"*\shell\ExtremeCompressor.Compress", "MUIVerb")
    assert not _exists(root, r"*\shell\ExtremeCompressor.Compress\command")


def test_uninstall_removes_the_old_flat_menu_too(root):
    _install_the_old_flat_menu(root)
    assert S.uninstall(root=root)
    assert _tree(root) == {}


def test_uninstall_removes_a_mix_of_old_and_new(root):
    _install_the_old_flat_menu(root)
    S.install(PREFIX, root=root, check_exists=False)
    _install_the_old_flat_menu(root)                        # a downgrade's installer ran afterwards
    assert S.status(PREFIX, root=root).legacy
    S.uninstall(root=root)
    assert _tree(root) == {}


# -- repair: what the installer runs on an update ----------------------------------------------

def test_repair_adds_nothing_where_there_is_no_menu(root):
    """A person who never added the menu, or removed it, must not get it back from an update."""
    assert S.repair(PREFIX, root=root, check_exists=False) is None
    assert _tree(root) == {}


def test_repair_turns_the_old_flat_menu_into_the_submenu(root):
    S.install(PREFIX, root=root, check_exists=False)
    fresh = _tree(root)
    S.uninstall(root=root)
    _install_the_old_flat_menu(root)
    assert S.repair(PREFIX, root=root, check_exists=False)
    assert _tree(root) == fresh


def test_repair_points_a_moved_install_here(root):
    S.install(OLD_PREFIX, root=root, check_exists=False)
    S.repair(PREFIX, root=root, check_exists=False)
    st = S.status(PREFIX, root=root)
    assert st.installed and not st.stale


def test_repair_does_not_claim_the_file_type_a_person_kept_free(root):
    """Installed with ``--no-associate``: bringing the menu up to date must not take .excmp after all."""
    S.install(OLD_PREFIX, root=root, check_exists=False, associate=False)
    S.repair(PREFIX, root=root, check_exists=False)
    assert not _exists(root, ".excmp")
    assert S.status(PREFIX, root=root).installed


def test_repair_leaves_another_programs_excmp_alone(root):
    _put(root, ".excmp", "", "SomeOther.Progid")
    S.install(OLD_PREFIX, root=root, check_exists=False)
    S.repair(PREFIX, root=root, check_exists=False)
    assert _read(root, ".excmp") == "SomeOther.Progid"


# -- the CLI ---------------------------------------------------------------------------------

@pytest.fixture
def cli(root, monkeypatch, tmp_path):
    """``excmp shell ...`` with every registry call routed to the throwaway root."""
    exe = tmp_path / "ExtremeCompressor.exe"
    exe.write_bytes(b"MZ")
    monkeypatch.setattr(S, "default_launcher", lambda: [str(exe)])
    for name in ("install", "uninstall", "status", "repair"):
        real = getattr(S, name)
        monkeypatch.setattr(S, name, (lambda r: lambda *a, **k: r(*a, **{"root": root, **k}))(real))

    def run(*argv):
        from excmp import cli as cli_mod
        return cli_mod.main(["shell", *argv])
    run.exe = exe
    return run


@windows_only
def test_the_cli_says_what_the_submenu_holds(cli, capsys):
    assert cli("install") == 0
    out = capsys.readouterr().out
    for caption in ("ExtremeCompressor", "Compress…", "Extract here", "Extract to a new folder", "Test archive",
                    "Open as archive", "Compare with a folder…", "Show more options"):
        assert caption in out
    assert cli("status") == 0
    assert capsys.readouterr().out.strip() == "installed"


@windows_only
def test_the_cli_reports_a_half_installed_submenu(cli, root, capsys):
    winreg = S._winreg()
    cli("install")
    S._delete_tree(winreg.HKEY_CURRENT_USER, rf"{root}\{by_type('.zip')}")
    capsys.readouterr()
    assert cli("status") == 1
    out = capsys.readouterr().out
    assert "not installed completely" in out and "missing" in out and "shell install" in out
    assert len(out) < 600                                   # a count and a few names, not 300 keys
    assert cli("install") == 0
    assert cli("status") == 0


@windows_only
def test_the_cli_reports_the_old_flat_menu_and_install_replaces_it(cli, root, capsys):
    _install_the_old_flat_menu(root, [str(cli.exe)])
    assert cli("status") == 2
    assert "older version" in capsys.readouterr().out
    assert cli("install") == 0
    capsys.readouterr()
    assert cli("status") == 0
    assert cli("uninstall") == 0
    assert _tree(root) == {}


@windows_only
def test_the_cli_repair_updates_a_menu_and_never_adds_one(cli, root, capsys):
    assert cli("repair") == 0
    assert "nothing to bring up to date" in capsys.readouterr().out
    assert _tree(root) == {}
    _install_the_old_flat_menu(root, [str(cli.exe)])
    assert cli("repair") == 0
    assert "up to date" in capsys.readouterr().out
    assert cli("status") == 0


# -- the installer: add on a first install, only repair on an update ----------------------------

def _iss() -> str:
    from pathlib import Path
    return (Path(__file__).resolve().parent.parent / "packaging" / "installer.iss").read_text(encoding="utf-8")


def _run_lines(action: str) -> list[str]:
    return [line for line in _iss().splitlines()
            if line.startswith("Filename:") and f'Parameters: "shell {action}"' in line]


def test_the_installer_adds_the_menu_on_a_first_install_only():
    """Setup remembers a ticked task. ``shell install`` on every update put the menu back for a person
    who had removed it in Settings (the in-app update is a silent Setup run)."""
    (install,) = _run_lines("install")
    assert "Tasks: contextmenu" in install and "Check: FirstInstall" in install
    (task,) = [line for line in _iss().splitlines() if line.startswith("Name: contextmenu")]
    assert "Check: FirstInstall" in task                     # no box to tick on an update either


def test_the_installer_repairs_on_an_update_and_never_adds():
    (repair,) = _run_lines("repair")
    assert "Check: IsUpgrade" in repair and "Tasks:" not in repair
    # ... and `repair` is the call that adds nothing where there is no menu (tested above).


def test_the_installer_knows_an_update_by_the_uninstall_entry_of_this_very_app():
    import re
    text = _iss()
    app_id = re.search(r"^AppId=\{(\{[0-9A-F-]+\})", text, re.M).group(1)
    looked_up = re.search(r"WasInstalled := RegKeyExists\(HKEY_CURRENT_USER,\s*'([^']+)'\)", text).group(1)
    assert looked_up == rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{app_id}_is1"
    # Decided before anything is installed: once [Run] runs, the entry exists on a first install too.
    setup = text[text.index("function InitializeSetup()"):]
    assert "WasInstalled :=" in setup[:setup.index("end;")]


def test_the_uninstaller_still_removes_the_whole_menu():
    lines = [line for line in _iss().splitlines() if 'Parameters: "shell uninstall"' in line]
    assert lines == ['Filename: "{app}\\excmp.exe"; Parameters: "shell uninstall"; Flags: runhidden; '
                     'RunOnceId: "RemoveShellMenu"']


# -- repair acts on a MENU, not on any stray key of ours (second review) ---------------------------

def test_repair_does_not_add_the_menu_because_a_lone_file_type_key_is_there(root):
    """Only ``ExtremeCompressor.Archive`` was left (a manual clean-up, or the association alone). That
    one key counted as "a menu is installed", and the next update wrote all 250 keys."""
    _put(root, "ExtremeCompressor.Archive", "", "ExtremeCompressor archive")
    before = _tree(root)
    assert S.status(PREFIX, root=root).found == ["ExtremeCompressor.Archive"]
    assert S.repair(PREFIX, root=root, check_exists=False) is None
    assert _tree(root) == before


def test_repair_does_not_add_the_menu_because_the_association_alone_is_there(root):
    S.install(PREFIX, root=root, check_exists=False)
    S.uninstall(root=root)
    for sub, value in (("ExtremeCompressor.Archive", "ExtremeCompressor archive"), (".excmp", "ExtremeCompressor.Archive"),
                       (r"ExtremeCompressor.Archive\shell", "open"),
                       (r"ExtremeCompressor.Archive\shell\open\command", S.command_line("extract", PREFIX))):
        _put(root, sub, "", value)
    before = _tree(root)
    assert S.repair(PREFIX, root=root, check_exists=False) is None
    assert _tree(root) == before


def test_repair_does_not_add_the_menu_because_somebody_left_a_value_of_their_own_under_our_key(root):
    S.install(PREFIX, root=root, check_exists=False)
    _put(root, FILES, "Position", "Top")
    S.uninstall(root=root)
    before = _tree(root)
    assert before                                            # their value, and the key that holds it, stayed
    assert S.repair(PREFIX, root=root, check_exists=False) is None
    assert _tree(root) == before


@pytest.mark.parametrize("present", [FILES, FOLDERS, by_type(".zip") + r"\shell\10ExtractHere"])
def test_repair_does_act_when_any_part_of_the_cascading_entry_is_there(root, present):
    S.install(PREFIX, root=root, check_exists=False)
    whole = _tree(root)
    winreg = S._winreg()
    for sub in (FILES, FOLDERS, *(by_type(ext) for ext in S.ARCHIVE_EXTENSIONS)):
        if not present.startswith(sub):
            S._delete_tree(winreg.HKEY_CURRENT_USER, rf"{root}\{sub}")
    assert S.repair(PREFIX, root=root, check_exists=False)
    assert _tree(root) == whole


# -- repair, third review: the file-type tree of 0.1.5 alone is not a menu either ------------------

def test_repair_does_not_add_the_menu_from_the_old_file_type_tree_alone(root):
    """0.1.5 was installed, and the person deleted its two "Compress with ExtremeCompressor" verbs by
    hand. What is left (the file type, with "Extract here" and "Verify archive" under it) made the next
    update write the whole submenu onto every file."""
    _install_the_old_flat_menu(root)
    winreg = S._winreg()
    for sub in (r"*\shell\ExtremeCompressor.Compress", r"Directory\shell\ExtremeCompressor.Compress"):
        S._delete_tree(winreg.HKEY_CURRENT_USER, rf"{root}\{sub}")
    before = _tree(root)
    assert S.status(PREFIX, root=root).legacy                 # Settings still offers the repair, by a click
    assert S.repair(PREFIX, root=root, check_exists=False) is None
    assert _tree(root) == before


@pytest.mark.parametrize("where", [r"*\shell", r"Directory\shell"])
def test_repair_acts_on_one_old_compress_verb_that_is_really_ours(root, where):
    S.install(PREFIX, root=root, check_exists=False)
    fresh = _tree(root)
    S.uninstall(root=root)
    _put(root, rf"{where}\ExtremeCompressor.Compress", "MUIVerb", "Compress with ExtremeCompressor")
    _put(root, rf"{where}\ExtremeCompressor.Compress\command", "", S.command_line("compress", OLD_PREFIX))
    assert S.repair(PREFIX, root=root, check_exists=False)
    assert not _exists(root, rf"{where}\ExtremeCompressor.Compress")
    fresh.pop(r"\.excmp", None)                               # the association was not ours before: not claimed
    assert _tree(root) == fresh


@pytest.mark.parametrize("command", [None, "", r'"C:\other\tool.exe" "%1"', r'"C:\x\ExtremeCompressor.exe" extract "%1"'])
def test_repair_does_not_act_on_a_key_with_our_old_name_and_not_our_command(root, command):
    """A lone key, or a verb somebody pointed at another program: not a menu of ours."""
    _put(root, r"*\shell\ExtremeCompressor.Compress", "MUIVerb", "Compress with ExtremeCompressor")
    if command is not None:
        _put(root, r"*\shell\ExtremeCompressor.Compress\command", "", command)
    before = _tree(root)
    assert S.repair(PREFIX, root=root, check_exists=False) is None
    assert _tree(root) == before


def test_another_programs_key_of_our_name_under_an_unknown_type_is_left_alone(root):
    """A key called ExtremeCompressor under a type we never listed, with values of its own, was taken for
    a type an earlier version of ours had listed: install and uninstall removed its caption and its verb."""
    _put(root, by_type(".foo"), "MUIVerb", "mine")
    _put(root, by_type(".foo"), "Custom", "x")
    _put(root, by_type(".foo") + r"\shell\10ExtractHere\command", "", "their command")
    theirs = {k: v for k, v in _tree(root).items()}
    S.install(PREFIX, root=root, check_exists=False)
    assert {k: v for k, v in _tree(root).items() if ".foo" in k} == {k: v for k, v in theirs.items() if ".foo" in k}
    S.uninstall(root=root)
    assert _tree(root) == theirs
