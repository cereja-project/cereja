"""Per-user Windows Explorer menu for Cereja file commands.

The menu lives under ``HKEY_CURRENT_USER\\Software\\Classes`` so it needs no
administrator rights and never touches machine-wide associations. Each target
gets one cascading ``Cereja`` entry whose items are declared in ``TARGETS``;
every item runs an existing ``cereja`` CLI command through this module's
runner, which keeps the console open when the command fails.

Extension-specific entries use ``SystemFileAssociations`` so they appear even
when another application owns the extension's ProgID.

Only the standard library is used. ``winreg`` is imported on demand, so this
module stays importable (and testable with a fake registry) on every platform.
"""

from __future__ import annotations

from dataclasses import dataclass
import ntpath
import os
import sys
from typing import Optional, Sequence

CLASSES = "Software\\Classes"
VERB_KEY = "CerejaMenu"
STORE_KEY = "Cereja.ShellMenu"
MENU_LABEL = "Cereja"
RUNNER_MODULE = "cereja.system._windows.shell_menu"


@dataclass(frozen=True, slots=True)
class MenuAction:
    key: str
    label: str
    command: str
    arguments: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class MenuTarget:
    name: str
    association: str
    actions: tuple[MenuAction, ...]


COMPRESS = MenuAction("compress", "Compress", "compress")
COMPRESS_ENCRYPT = MenuAction("compress-encrypt", "Compress and encrypt", "compress", ("--encrypt",))
ENCRYPT = MenuAction("encrypt", "Encrypt", "encrypt")
DECOMPRESS = MenuAction("decompress", "Decompress", "decompress")
DECRYPT = MenuAction("decrypt", "Decrypt", "decrypt")

TARGETS = (
    MenuTarget("files", "*", (COMPRESS, COMPRESS_ENCRYPT, ENCRYPT)),
    MenuTarget("directories", "Directory", (COMPRESS, COMPRESS_ENCRYPT)),
    MenuTarget("cjz", "SystemFileAssociations\\.cjz", (DECOMPRESS,)),
    MenuTarget("enc", "SystemFileAssociations\\.enc", (DECRYPT,)),
)

# Entries written by hand before this command existed, checked under HKLM and
# HKCU. They are reported, never removed: they are not this module's keys, and
# the machine-wide ones need administrator rights.
LEGACY_KEYS = (
    "Software\\Classes\\*\\shell\\Cereja",
    "Software\\Classes\\Directory\\shell\\Cereja",
    "Software\\Classes\\.cjz\\shell\\Cereja",
    "Software\\Classes\\.enc\\shell\\Cereja",
    "Software\\Classes\\.enc\\shell\\Cereja.Decrypt",
)
LEGACY_COMMAND_STORE = "SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Explorer\\CommandStore\\shell"


def validate_actions(targets: Sequence[MenuTarget] = TARGETS) -> None:
    """Fail when a menu item names a CLI command or option that does not exist."""
    import importlib

    from cereja.commands.registry import COMMANDS

    known = {command.name: command for command in COMMANDS}
    for target in targets:
        keys = [action.key for action in target.actions]
        if len(keys) != len(set(keys)):
            raise ValueError(f"Duplicate menu item in {target.name}")
        for action in target.actions:
            spec = known.get(action.command)
            if spec is None:
                raise ValueError(f"Menu item {action.key!r} uses unknown command {action.command!r}")
            parser = importlib.import_module(spec.module).create_parser()
            try:
                parser.parse_args([*action.arguments, "selected-path"])
            except SystemExit:
                raise ValueError(f"Menu item {action.key!r} passes invalid arguments to {action.command!r}") from None


def console_interpreter(executable: Optional[str] = None) -> str:
    """Return a console Python: commands may prompt for passwords."""
    executable = executable or sys.executable
    if not executable:
        raise RuntimeError("Cannot determine the Python interpreter")
    folder, name = ntpath.split(executable)
    if name.lower() == "pythonw.exe":
        return ntpath.join(folder, "python.exe")
    return executable


def command_line(action: MenuAction, interpreter: str) -> str:
    # -P: Explorer starts verbs in the selected item's folder, which may be
    # untrusted (Downloads); never import modules from it.
    parts = [f'"{interpreter}"', "-P", "-m", RUNNER_MODULE, action.command, *action.arguments, '"%1"']
    return " ".join(parts)


def expected_entries(interpreter: str, targets: Sequence[MenuTarget] = TARGETS) -> dict:
    """Map each key path below the classes root to its expected values."""
    entries = {}
    for target in targets:
        store = f"{STORE_KEY}\\{target.name}"
        entries[f"{target.association}\\shell\\{VERB_KEY}"] = {
            "MUIVerb": MENU_LABEL,
            "ExtendedSubCommandsKey": store,
        }
        for action in target.actions:
            verb = f"{store}\\shell\\{action.key}"
            entries[verb] = {"MUIVerb": action.label}
            entries[f"{verb}\\command"] = {"": command_line(action, interpreter)}
    return entries


def _registry(registry):
    if registry is not None:
        return registry
    if os.name != "nt":
        raise RuntimeError("The Explorer menu is available on Windows only")
    import winreg

    return winreg


def _delete_tree(registry, root, path: str) -> bool:
    try:
        key = registry.OpenKey(root, path, 0, registry.KEY_ALL_ACCESS)
    except FileNotFoundError:
        return False
    with key:
        while True:
            try:
                child = registry.EnumKey(key, 0)
            except OSError:
                break
            _delete_tree(registry, root, f"{path}\\{child}")
    registry.DeleteKey(root, path)
    return True


def _read_values(registry, root, path: str) -> Optional[dict]:
    try:
        key = registry.OpenKey(root, path, 0, registry.KEY_READ)
    except FileNotFoundError:
        return None
    values = {}
    with key:
        index = 0
        while True:
            try:
                name, value, _ = registry.EnumValue(key, index)
            except OSError:
                break
            values[name] = value
            index += 1
    return values


def _subkeys(registry, root, path: str) -> list:
    try:
        key = registry.OpenKey(root, path, 0, registry.KEY_READ)
    except FileNotFoundError:
        return []
    names = []
    with key:
        index = 0
        while True:
            try:
                names.append(registry.EnumKey(key, index))
            except OSError:
                break
            index += 1
    return names


def uninstall(*, registry=None, classes: str = CLASSES, targets: Sequence[MenuTarget] = TARGETS) -> bool:
    """Remove only the keys this module owns. Return whether anything existed."""
    registry = _registry(registry)
    root = registry.HKEY_CURRENT_USER
    removed = False
    for target in targets:
        removed |= _delete_tree(registry, root, f"{classes}\\{target.association}\\shell\\{VERB_KEY}")
    removed |= _delete_tree(registry, root, f"{classes}\\{STORE_KEY}")
    return removed


def install(*, registry=None, classes: str = CLASSES, interpreter: Optional[str] = None,
            targets: Sequence[MenuTarget] = TARGETS) -> dict:
    """Write the menu for the current user, replacing a previous Cereja menu."""
    validate_actions(targets)
    registry = _registry(registry)
    interpreter = console_interpreter(interpreter)
    entries = expected_entries(interpreter, targets)
    root = registry.HKEY_CURRENT_USER
    # Write over the previous menu first and prune afterwards, so a failure
    # midway leaves the old items in place instead of no menu at all.
    try:
        for path, values in entries.items():
            with registry.CreateKeyEx(root, f"{classes}\\{path}", 0, registry.KEY_WRITE) as key:
                for name, value in values.items():
                    registry.SetValueEx(key, name, 0, registry.REG_SZ, value)
                for name in set(_read_values(registry, root, f"{classes}\\{path}") or {}) - set(values):
                    registry.DeleteValue(key, name)
        for target in targets:
            wanted = {action.key for action in target.actions}
            shell = f"{classes}\\{STORE_KEY}\\{target.name}\\shell"
            for extra in _subkeys(registry, root, shell):
                if extra not in wanted:
                    _delete_tree(registry, root, f"{shell}\\{extra}")
    except OSError as exc:
        raise OSError(f"Could not finish writing the menu ({exc}); run install again") from exc
    return entries


def _command_interpreter(command: str) -> Optional[str]:
    if command.startswith('"'):
        end = command.find('"', 1)
        if end > 1:
            return command[1:end]
    return None


def status(*, registry=None, classes: str = CLASSES, interpreter: Optional[str] = None,
           targets: Sequence[MenuTarget] = TARGETS, exists=os.path.exists) -> list:
    """Return problems with this module's menu; empty means it is complete.

    Entries left by older hand-made menus are reported by ``legacy_entries``.
    """
    registry = _registry(registry)
    root = registry.HKEY_CURRENT_USER
    interpreter = console_interpreter(interpreter)
    expected = expected_entries(interpreter, targets)
    problems = []
    for path, values in expected.items():
        found = _read_values(registry, root, f"{classes}\\{path}")
        if found is None:
            problems.append(f"Missing: {path}")
            continue
        for name, value in values.items():
            if found.get(name) != value:
                shown = name or "(default)"
                problems.append(f"Different {shown} in {path}: {found.get(name)!r}, expected {value!r}")
                used = _command_interpreter(found.get(name) or "") if not name else None
                if used and not exists(used):
                    problems.append(f"Interpreter not found: {used}")
    for target in targets:
        wanted = {action.key for action in target.actions}
        for extra in _subkeys(registry, root, f"{classes}\\{STORE_KEY}\\{target.name}\\shell"):
            if extra not in wanted:
                problems.append(f"Unexpected item: {STORE_KEY}\\{target.name}\\shell\\{extra}")
    return problems


def legacy_entries(*, registry=None) -> list:
    """Report entries left by older, hand-made menus. Reading never fails."""
    registry = _registry(registry)
    notes = []
    for hive, label in ((registry.HKEY_LOCAL_MACHINE, "HKLM"), (registry.HKEY_CURRENT_USER, "HKCU")):
        try:
            found = [path for path in LEGACY_KEYS if _read_values(registry, hive, path) is not None]
            if label == "HKLM":
                found.extend(
                    f"{LEGACY_COMMAND_STORE}\\{name}"
                    for name in _subkeys(registry, hive, LEGACY_COMMAND_STORE)
                    if name.startswith("Cereja.")
                )
        except OSError as exc:
            notes.append(f"Could not check old menu entries in {label}: {exc}")
            continue
        hint = "remove as administrator" if label == "HKLM" else "remove it"
        notes.extend(f"Old hand-made menu entry ({hint}): {label}\\{path}" for path in found)
    return notes


def run(argv: Optional[Sequence[str]] = None, *, prompt=input) -> int:
    """Run one menu item and keep its console open when it fails."""
    from cereja.entrypoint import main

    args = list(sys.argv[1:] if argv is None else argv)
    try:
        code = main(args)
    except SystemExit as exc:
        code = 0 if exc.code is None else exc.code if isinstance(exc.code, int) else 1
    except KeyboardInterrupt:
        print("Cancelled.", file=sys.stderr)
        code = 130
    except Exception as exc:  # Explorer closes the console; show every failure.
        print(f"Error: {exc}", file=sys.stderr)
        code = 1
    code = code if isinstance(code, int) else 1
    if code != 0:
        try:
            prompt("Press Enter to close this window.")
        except EOFError:
            pass
    return code


if __name__ == "__main__":
    raise SystemExit(run())
