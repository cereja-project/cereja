import io
import os
import sys
import unittest
import uuid
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from cereja.system._windows import shell_menu
from cereja.system._windows.shell_menu import MenuAction, MenuTarget

INTERPRETER = "C:\\Python\\python.exe"


class _Key:
    def __init__(self, registry, root, path):
        self.registry, self.root, self.path = registry, root, path

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeRegistry:
    """Minimal in-memory stand-in for the winreg calls used by shell_menu."""

    HKEY_CURRENT_USER = "HKCU"
    HKEY_LOCAL_MACHINE = "HKLM"
    KEY_READ = KEY_WRITE = KEY_ALL_ACCESS = 0
    REG_SZ = 1

    def __init__(self):
        self.keys = {}

    @staticmethod
    def _norm(path):
        return path.lower()

    def add(self, root, path, **values):
        parts = path.split("\\")
        for end in range(1, len(parts) + 1):
            self.keys.setdefault((root, self._norm("\\".join(parts[:end]))), ("\\".join(parts[:end]), {}))
        self.keys[(root, self._norm(path))][1].update(values)

    def CreateKeyEx(self, root, path, reserved, access):
        self.add(root, path)
        return _Key(self, root, path)

    def OpenKey(self, root, path, reserved=0, access=0):
        if (root, self._norm(path)) not in self.keys:
            raise FileNotFoundError(path)
        return _Key(self, root, path)

    fail_after = None

    def SetValueEx(self, key, name, reserved, kind, value):
        if self.fail_after is not None:
            if self.fail_after == 0:
                raise PermissionError("blocked")
            self.fail_after -= 1
        values = self.keys[(key.root, self._norm(key.path))][1]
        # Like the real registry, keep the existing spelling of a value name.
        name = next((current for current in values if current.casefold() == name.casefold()), name)
        values[name] = value

    def DeleteValue(self, key, name):
        del self.keys[(key.root, self._norm(key.path))][1][name]

    def _children(self, key):
        prefix = self._norm(key.path) + "\\"
        names = sorted({
            original[len(prefix):].split("\\")[0]
            for (root, path), (original, _) in self.keys.items()
            if root == key.root and path.startswith(prefix)
        })
        return names

    def EnumKey(self, key, index):
        children = self._children(key)
        if index >= len(children):
            raise OSError("no more keys")
        return children[index]

    def EnumValue(self, key, index):
        values = list(self.keys[(key.root, self._norm(key.path))][1].items())
        if index >= len(values):
            raise OSError("no more values")
        name, value = values[index]
        return name, value, self.REG_SZ

    def DeleteKey(self, root, path):
        if self._children(_Key(self, root, path)):
            raise PermissionError("key has subkeys")
        del self.keys[(root, self._norm(path))]

    def values(self, root, path):
        entry = self.keys.get((root, self._norm(path)))
        return None if entry is None else dict(entry[1])

    def paths(self, root):
        return {original for (key_root, _), (original, _) in self.keys.items() if key_root == root}


class MenuSpecTest(unittest.TestCase):
    def test_every_item_runs_an_existing_cli_command(self):
        shell_menu.validate_actions()

    def test_validation_rejects_unknown_command(self):
        # Negative control: the old hand-made menu called a command that no longer exists.
        stale = MenuTarget("files", "*", (MenuAction("copy-path", "Copy path", "copy-as-path"),))
        with self.assertRaisesRegex(ValueError, "unknown command"):
            shell_menu.validate_actions((stale,))

    def test_validation_rejects_unknown_option_quietly(self):
        stale = MenuTarget("files", "*", (MenuAction("encrypt", "Encrypt", "encrypt", ("--recursive",)),))
        stderr = io.StringIO()
        with self.assertRaisesRegex(ValueError, "invalid arguments"), redirect_stderr(stderr):
            shell_menu.validate_actions((stale,))
        self.assertEqual(stderr.getvalue(), "")

    def test_files_offer_encrypt_and_encrypted_archives_offer_decrypt(self):
        by_name = {target.name: target for target in shell_menu.TARGETS}
        self.assertIn("encrypt", [action.key for action in by_name["files"].actions])
        self.assertEqual(by_name["enc"].actions[0].command, "decrypt")
        self.assertEqual(by_name["cjz"].actions[0].command, "decompress")

    def test_items_never_force_overwrite(self):
        for target in shell_menu.TARGETS:
            for action in target.actions:
                self.assertNotIn("--force", action.arguments)

    def test_extension_items_do_not_depend_on_the_extension_owner(self):
        for target in shell_menu.TARGETS:
            if target.association.startswith("."):
                self.fail(f"{target.name} would be hidden when another app owns the ProgID")

    def test_command_line_quotes_interpreter_and_selected_path(self):
        line = shell_menu.command_line(shell_menu.COMPRESS_ENCRYPT, "C:\\Program Files\\Python\\python.exe")
        self.assertEqual(
            line,
            '"C:\\Program Files\\Python\\python.exe" -P -m cereja.system._windows.shell_menu '
            'compress --encrypt "%1"',
        )

    def test_pythonw_is_replaced_by_console_python(self):
        self.assertEqual(shell_menu.console_interpreter("C:\\Py\\pythonw.exe"), "C:\\Py\\python.exe")
        self.assertEqual(shell_menu.console_interpreter("C:\\Py\\python.exe"), "C:\\Py\\python.exe")
        self.assertEqual(shell_menu.console_interpreter("C:\\Py\\pythonw3.11.exe"), "C:\\Py\\python3.11.exe")


class MenuRegistryTest(unittest.TestCase):
    def setUp(self):
        self.registry = FakeRegistry()

    def install(self):
        return shell_menu.install(registry=self.registry, interpreter=INTERPRETER)

    def test_install_writes_cascades_and_direct_entries(self):
        self.install()
        files = self.registry.values("HKCU", "Software\\Classes\\*\\shell\\CerejaMenu.files")
        self.assertEqual(files, {"MUIVerb": "Cereja", "ExtendedSubCommandsKey": "Cereja.ShellMenu\\files"})
        command = self.registry.values("HKCU", "Software\\Classes\\Cereja.ShellMenu\\files\\shell\\encrypt\\command")
        self.assertEqual(command[""], f'"{INTERPRETER}" -P -m cereja.system._windows.shell_menu encrypt "%1"')
        enc = "Software\\Classes\\SystemFileAssociations\\.enc\\shell\\CerejaMenu.enc"
        self.assertEqual(self.registry.values("HKCU", enc), {"MUIVerb": "Decrypt with Cereja"})
        self.assertIn(" decrypt ", self.registry.values("HKCU", enc + "\\command")[""])

    def test_verb_names_differ_between_targets_that_meet_on_one_file(self):
        # Explorer merges same-named verbs from "*" and SystemFileAssociations.
        names = [shell_menu.verb_path(target).rsplit("\\", 1)[1].casefold() for target in shell_menu.TARGETS]
        self.assertEqual(len(names), len(set(names)))
        labels = [values["MUIVerb"] for path, values in shell_menu.expected_entries(INTERPRETER).items()
                  if "\\shell\\CerejaMenu." in path and not path.endswith("command")]
        self.assertEqual(labels.count("Cereja"), 2, labels)

    def test_install_then_status_reports_nothing(self):
        self.install()
        self.assertEqual(shell_menu.status(registry=self.registry, interpreter=INTERPRETER), [])

    def test_status_detects_a_dropped_item(self):
        # Negative control for the reported regression: Encrypt vanished from the menu.
        self.install()
        shell_menu._delete_tree(self.registry, "HKCU", "Software\\Classes\\Cereja.ShellMenu\\files\\shell\\encrypt")
        problems = shell_menu.status(registry=self.registry, interpreter=INTERPRETER)
        self.assertTrue(any("files\\shell\\encrypt" in problem for problem in problems), problems)

    def test_status_detects_a_moved_interpreter(self):
        shell_menu.install(registry=self.registry, interpreter="C:\\Old\\python.exe")
        problems = shell_menu.status(registry=self.registry, interpreter=INTERPRETER, exists=lambda path: False)
        self.assertEqual(problems.count("Interpreter not found: C:\\Old\\python.exe"), 1, problems)

    def test_status_detects_unexpected_items(self):
        self.install()
        self.registry.add("HKCU", "Software\\Classes\\Cereja.ShellMenu\\files\\shell\\copy-path\\command", **{"": "x"})
        problems = shell_menu.status(registry=self.registry, interpreter=INTERPRETER)
        self.assertIn("Unexpected item: Cereja.ShellMenu\\files\\shell\\copy-path", problems)

    def test_legacy_entries_are_reported_in_both_hives_without_touching_them(self):
        self.install()
        self.registry.add("HKLM", "Software\\Classes\\*\\shell\\Cereja", SubCommands="Cereja.Compress")
        self.registry.add("HKLM", shell_menu.LEGACY_COMMAND_STORE + "\\Cereja.Encrypt")
        self.registry.add("HKLM", shell_menu.LEGACY_COMMAND_STORE + "\\Windows.Copy")
        self.registry.add("HKCU", "Software\\Classes\\.enc\\shell\\Cereja", MUIVerb="Cereja")
        before = (self.registry.paths("HKLM"), self.registry.paths("HKCU"))
        notes = shell_menu.legacy_entries(registry=self.registry)
        self.assertEqual(len(notes), 3, notes)
        self.assertIn("HKLM\\" + shell_menu.LEGACY_COMMAND_STORE + "\\Cereja.Encrypt", "\n".join(notes))
        self.assertIn("HKCU\\Software\\Classes\\.enc\\shell\\Cereja", "\n".join(notes))
        self.assertEqual((self.registry.paths("HKLM"), self.registry.paths("HKCU")), before)
        # Old entries are reported apart: they do not make the new menu incomplete.
        self.assertEqual(shell_menu.status(registry=self.registry, interpreter=INTERPRETER), [])

    def test_unreadable_legacy_location_is_a_note_not_an_error(self):
        original = self.registry.OpenKey

        def locked(root, path, *args):
            if root == "HKLM":
                raise PermissionError("Access is denied")
            return original(root, path, *args)

        self.registry.add("HKCU", "Software\\Classes\\*\\shell\\Cereja")
        self.registry.OpenKey = locked
        notes = shell_menu.legacy_entries(registry=self.registry)
        self.assertEqual(len(notes), len(shell_menu.LEGACY_KEYS) + 2, notes)
        self.assertTrue(notes[0].startswith("Could not check HKLM\\") and notes[0].endswith("Access is denied"))
        self.assertIn("Old hand-made menu entry (remove it): HKCU\\Software\\Classes\\*\\shell\\Cereja", notes)

    def test_failed_write_keeps_previous_items(self):
        shell_menu.install(registry=self.registry, interpreter="C:\\Old\\python.exe")
        self.registry.fail_after = 3
        with self.assertRaisesRegex(OSError, "run install again"):
            self.install()
        self.registry.fail_after = None
        for path in shell_menu.expected_entries(INTERPRETER):
            if path.endswith("\\command"):
                self.assertIsNotNone(self.registry.values("HKCU", "Software\\Classes\\" + path), path)

    def test_install_drops_stale_values(self):
        self.registry.add("HKCU", "Software\\Classes\\*\\shell\\CerejaMenu.files", SubCommands="Cereja.CopyAsPath")
        self.install()
        values = self.registry.values("HKCU", "Software\\Classes\\*\\shell\\CerejaMenu.files")
        self.assertNotIn("SubCommands", values)

    def test_status_reports_stray_values(self):
        self.install()
        self.registry.add("HKCU", "Software\\Classes\\*\\shell\\CerejaMenu.files", SubCommands="")
        problems = shell_menu.status(registry=self.registry, interpreter=INTERPRETER)
        self.assertEqual(problems, ["Unexpected value SubCommands in *\\shell\\CerejaMenu.files"])

    def test_install_keeps_items_whose_names_differ_only_in_case(self):
        # Registry names are case-insensitive: writing into "Encrypt" must not prune it.
        self.registry.add("HKCU", "Software\\Classes\\Cereja.ShellMenu\\files\\shell\\Encrypt\\command",
                          **{"": "old"})
        self.registry.add("HKCU", "Software\\Classes\\*\\shell\\CerejaMenu.files", muiverb="Old")
        self.install()
        self.assertEqual(shell_menu.status(registry=self.registry, interpreter=INTERPRETER), [])

    def test_single_item_targets_leave_no_store_keys(self):
        self.registry.add("HKCU", "Software\\Classes\\Cereja.ShellMenu\\enc\\shell\\decrypt\\command")
        self.install()
        self.assertFalse([path for path in self.registry.paths("HKCU") if "Cereja.ShellMenu\\enc" in path])

    def test_install_replaces_previous_menu(self):
        shell_menu.install(registry=self.registry, interpreter="C:\\Old\\python.exe")
        self.registry.add("HKCU", "Software\\Classes\\Cereja.ShellMenu\\files\\shell\\stale")
        self.install()
        self.assertEqual(shell_menu.status(registry=self.registry, interpreter=INTERPRETER), [])

    def test_uninstall_removes_only_cereja_keys(self):
        self.registry.add("HKCU", "Software\\Classes\\*\\shell\\Other\\command", **{"": "other"})
        self.registry.add("HKCU", "Software\\Classes\\Directory\\shell\\Other")
        self.install()
        self.assertTrue(shell_menu.uninstall(registry=self.registry))
        remaining = self.registry.paths("HKCU")
        self.assertFalse([path for path in remaining if "Cereja" in path], remaining)
        self.assertIn("Software\\Classes\\*\\shell\\Other\\command", remaining)
        self.assertIn("Software\\Classes\\Directory\\shell\\Other", remaining)
        self.assertFalse(shell_menu.uninstall(registry=self.registry))

    def test_delete_tree_ends_when_a_child_vanishes(self):
        self.install()
        original = self.registry.OpenKey
        store = "Software\\Classes\\Cereja.ShellMenu\\files\\shell\\encrypt"

        def racing(root, path, *args):
            if path.lower() == store.lower():
                self.registry.OpenKey = original
                shell_menu._delete_tree(self.registry, root, path)  # another process removes it
                raise FileNotFoundError(path)
            return original(root, path, *args)

        self.registry.OpenKey = racing
        self.assertTrue(shell_menu.uninstall(registry=self.registry))
        self.assertFalse([path for path in self.registry.paths("HKCU") if "Cereja" in path])

    def test_non_windows_without_registry_is_a_clear_error(self):
        if os.name == "nt":
            self.skipTest("POSIX only")
        with self.assertRaisesRegex(RuntimeError, "Windows only"):
            shell_menu.status()


class MenuRunnerTest(unittest.TestCase):
    def test_success_closes_without_prompt(self):
        prompts = []
        with patch("cereja.entrypoint.main", return_value=0) as main:
            code = shell_menu.run(["encrypt", "C:\\a.txt"], prompt=prompts.append)
        self.assertEqual(code, 0)
        main.assert_called_once_with(["encrypt", "C:\\a.txt"])
        self.assertEqual(prompts, [])

    def test_failure_keeps_console_open(self):
        prompts = []
        with patch("cereja.entrypoint.main", return_value=1):
            code = shell_menu.run(["encrypt", "C:\\a.txt"], prompt=prompts.append)
        self.assertEqual(code, 1)
        self.assertEqual(len(prompts), 1)

    def test_successful_exit_without_code_closes_without_prompt(self):
        prompts = []
        with patch("cereja.entrypoint.main", side_effect=SystemExit(None)):
            self.assertEqual(shell_menu.run(["x"], prompt=prompts.append), 0)
        self.assertEqual(prompts, [])

    def test_text_exit_message_is_shown(self):
        stderr = io.StringIO()
        with patch("cereja.entrypoint.main", side_effect=SystemExit("Output already exists")), redirect_stderr(stderr):
            self.assertEqual(shell_menu.run(["x"], prompt=lambda text: None), 1)
        self.assertIn("Output already exists", stderr.getvalue())

    def test_usage_error_crash_and_ctrl_c_keep_console_open(self):
        for effect in (SystemExit(2), RuntimeError("boom"), KeyboardInterrupt()):
            prompts = []
            with patch("cereja.entrypoint.main", side_effect=effect), redirect_stderr(io.StringIO()):
                code = shell_menu.run(["x"], prompt=prompts.append)
            self.assertNotEqual(code, 0)
            self.assertEqual(len(prompts), 1)


class MenuCliTest(unittest.TestCase):
    def run_cli(self, argv):
        from cereja.entrypoint import main

        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(argv)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_status_exit_code_follows_problems(self):
        with patch.object(shell_menu, "status", return_value=[]), \
                patch.object(shell_menu, "legacy_entries", return_value=[]):
            self.assertEqual(self.run_cli(["system", "menu", "status"])[0], 0)
        with patch.object(shell_menu, "status", return_value=["Missing: x"]), \
                patch.object(shell_menu, "legacy_entries", return_value=[]):
            code, stdout, _ = self.run_cli(["system", "menu", "status"])
        self.assertEqual(code, 1)
        self.assertIn("Missing: x", stdout)

    def test_install_reports_legacy_entries(self):
        with patch.object(shell_menu, "install"), \
                patch.object(shell_menu, "legacy_entries", return_value=["Old hand-made menu entry: y"]):
            code, stdout, _ = self.run_cli(["system", "menu", "install"])
        self.assertEqual(code, 0)
        self.assertIn("installed", stdout)
        self.assertIn("Old hand-made menu entry: y", stdout)

    def test_status_with_only_legacy_entries_succeeds(self):
        with patch.object(shell_menu, "status", return_value=[]), \
                patch.object(shell_menu, "legacy_entries", return_value=["Old hand-made menu entry: y"]):
            code, stdout, _ = self.run_cli(["system", "menu", "status"])
        self.assertEqual(code, 0)
        self.assertIn("up to date", stdout)
        self.assertIn("Old hand-made menu entry: y", stdout)

    def test_errors_are_reported_without_traceback(self):
        with patch.object(shell_menu, "status", side_effect=RuntimeError("Windows only")):
            code, _, stderr = self.run_cli(["system", "menu", "status"])
        self.assertEqual(code, 1)
        self.assertEqual(stderr.strip(), "Error: Windows only")


@unittest.skipUnless(sys.platform == "win32", "real registry round trip needs Windows")
class RealRegistryTest(unittest.TestCase):
    """Writes under a throwaway HKCU key that Explorer never reads, then removes it."""

    def setUp(self):
        import winreg

        self.winreg = winreg
        self.base = f"Software\\CerejaTests\\{uuid.uuid4().hex}"
        self.classes = f"{self.base}\\Classes"

    def tearDown(self):
        shell_menu._delete_tree(self.winreg, self.winreg.HKEY_CURRENT_USER, self.base)
        try:
            self.winreg.DeleteKey(self.winreg.HKEY_CURRENT_USER, "Software\\CerejaTests")
        except OSError:
            pass

    def test_install_status_uninstall_round_trip(self):
        kwargs = dict(registry=self.winreg, classes=self.classes, interpreter=sys.executable)
        shell_menu.install(**kwargs)
        self.assertEqual(shell_menu.status(**kwargs), [])
        shell_menu._delete_tree(self.winreg, self.winreg.HKEY_CURRENT_USER,
                                f"{self.classes}\\Cereja.ShellMenu\\files\\shell\\encrypt")
        self.assertTrue(shell_menu.status(**kwargs))
        self.assertTrue(shell_menu.uninstall(registry=self.winreg, classes=self.classes))
        leftovers = []
        try:
            key = self.winreg.OpenKey(self.winreg.HKEY_CURRENT_USER, self.classes)
        except FileNotFoundError:
            key = None
        if key is not None:
            with key:
                index = 0
                while True:
                    try:
                        leftovers.append(self.winreg.EnumKey(key, index))
                    except OSError:
                        break
                    index += 1
        self.assertEqual([name for name in leftovers if name not in ("*", "Directory", "SystemFileAssociations")], [])


if __name__ == "__main__":
    unittest.main()
