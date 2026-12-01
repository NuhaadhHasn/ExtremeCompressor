"""An in-memory stand-in for the part of ``winreg`` that ``excmp.shellmenu`` uses.

The Explorer menu's tests used to write under a throwaway key of the REAL registry
(``HKCU\\Software\\ExtremeCompressorTests\\<uuid>``) and delete it afterwards. A test run that is
killed never reaches "afterwards", and on a shared machine the low-memory reaper does kill runs. With
this fake nothing a test does can outlive the test, the tests can use the real root's own name
(``Software\\Classes``), and they run on any platform.

It behaves like the registry where the menu's code depends on it: key and value names are found
whatever their case and keep the case they were made with, a key with subkeys cannot be deleted,
a missing key or value is ``FileNotFoundError``, enumeration past the end is ``OSError``, and a
value of the wrong Python type for its registry type is refused.

What keeps it honest: with ``EXCMP_REAL_REGISTRY_TESTS=1`` every test in
``tests/test_explorer_submenu.py`` runs a second time against the real ``winreg``, under a throwaway
key. Off by default.
"""

from __future__ import annotations


class _Node:
    def __init__(self, name: str) -> None:
        self.name = name
        self.subkeys: dict[str, _Node] = {}              # lower-cased name -> node
        self.values: dict[str, tuple[str, object, int]] = {}   # lower-cased name -> (name, value, type)


class _Handle:
    def __init__(self, node: _Node) -> None:
        self.node = node
        self.closed = False

    def __enter__(self) -> "_Handle":
        return self

    def __exit__(self, *exc) -> None:
        self.closed = True

    def Close(self) -> None:                             # noqa: N802 (winreg's name)
        self.closed = True


class FakeRegistry:
    """Pass an instance wherever the code would use the ``winreg`` module."""

    HKEY_CURRENT_USER = "HKEY_CURRENT_USER"
    KEY_READ = 0x20019
    KEY_WRITE = 0x20006
    KEY_ALL_ACCESS = 0xF003F
    REG_SZ = 1
    REG_EXPAND_SZ = 2
    REG_BINARY = 3
    REG_DWORD = 4

    def __init__(self, existing: tuple[str, ...] = (r"Software\Classes",)) -> None:
        self._hives: dict[str, _Node] = {self.HKEY_CURRENT_USER: _Node("")}
        self.writes = 0                                  # how many times anything was changed
        for path in existing:                            # keys Windows always has
            self._walk(self.HKEY_CURRENT_USER, path, create=True)
        self.writes = 0

    # -- plumbing -------------------------------------------------------------------------------
    def _root(self, hive) -> _Node:
        if isinstance(hive, _Handle):
            return hive.node
        return self._hives[hive]

    def _walk(self, hive, path: str, create: bool = False) -> _Node:
        node = self._root(hive)
        for part in [p for p in path.split("\\") if p]:
            child = node.subkeys.get(part.lower())
            if child is None:
                if not create:
                    raise FileNotFoundError(2, "The system cannot find the file specified", path)
                child = node.subkeys[part.lower()] = _Node(part)
                self.writes += 1
            node = child
        return node

    # -- the winreg functions the menu uses -----------------------------------------------------
    def OpenKey(self, hive, path, reserved=0, access=KEY_READ) -> _Handle:     # noqa: N802
        return _Handle(self._walk(hive, path))

    def CreateKeyEx(self, hive, path, reserved=0, access=KEY_WRITE) -> _Handle:   # noqa: N802
        return _Handle(self._walk(hive, path, create=True))

    def CloseKey(self, handle) -> None:                  # noqa: N802
        handle.closed = True

    def DeleteKey(self, hive, path) -> None:             # noqa: N802
        parts = [p for p in path.split("\\") if p]
        parent = self._walk(hive, "\\".join(parts[:-1]))
        node = parent.subkeys.get(parts[-1].lower())
        if node is None:
            raise FileNotFoundError(2, "The system cannot find the file specified", path)
        if node.subkeys:
            raise PermissionError(5, "Access is denied", path)       # what Windows says for a key with subkeys
        del parent.subkeys[parts[-1].lower()]
        self.writes += 1

    def SetValueEx(self, key, name, reserved, kind, value) -> None:   # noqa: N802
        if kind in (self.REG_SZ, self.REG_EXPAND_SZ) and not isinstance(value, str):
            raise ValueError("Could not convert the data to the specified type.")
        if kind == self.REG_DWORD and (not isinstance(value, int) or isinstance(value, bool)):
            raise ValueError("Could not convert the data to the specified type.")
        key.node.values[name.lower()] = (name, value, kind)
        self.writes += 1

    def QueryValueEx(self, key, name):                   # noqa: N802
        try:
            _name, value, kind = key.node.values[name.lower()]
        except KeyError:
            raise FileNotFoundError(2, "The system cannot find the file specified") from None
        return value, kind

    def DeleteValue(self, key, name) -> None:            # noqa: N802
        if name.lower() not in key.node.values:
            raise FileNotFoundError(2, "The system cannot find the file specified")
        del key.node.values[name.lower()]
        self.writes += 1

    def QueryInfoKey(self, key):                         # noqa: N802
        return len(key.node.subkeys), len(key.node.values), 0

    def EnumKey(self, key, index: int) -> str:           # noqa: N802
        names = sorted((n.name for n in key.node.subkeys.values()), key=str.lower)
        if not 0 <= index < len(names):
            raise OSError(259, "No more data is available")
        return names[index]

    def EnumValue(self, key, index: int):                # noqa: N802
        values = sorted(key.node.values.values(), key=lambda v: v[0].lower())
        if not 0 <= index < len(values):
            raise OSError(259, "No more data is available")
        return values[index]
