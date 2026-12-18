"""Atomic publication and the interprocess file lock in cereja.file."""

import errno
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import cereja
from cereja.file import FileIO, atomic_open, atomic_write, file_lock

ROOT = Path(__file__).resolve().parents[1]

HOLD_LOCK = """
import sys
from cereja.file import file_lock
with file_lock(sys.argv[1]):
    print("locked", flush=True)
    sys.stdin.readline()
"""


def _read_bytes(path):
    """Read ``path``; on Windows a reader may briefly be refused while a rename replaces it."""
    while True:
        try:
            return path.read_bytes()
        except PermissionError:
            if os.name != "nt":
                raise
            time.sleep(0.001)


class AtomicWriteTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def leftovers(self, folder=None):
        return sorted(p.name for p in (folder or self.root).iterdir() if p.name.endswith(".tmp"))

    def test_exports_are_the_same_objects_from_the_package_and_the_root(self):
        self.assertIs(cereja.atomic_write, atomic_write)
        self.assertIs(cereja.atomic_open, atomic_open)
        self.assertIs(cereja.file_lock, file_lock)

    def test_writes_text_without_newline_translation_and_bytes_as_is(self):
        target = self.root / "nested" / "dir" / "out.txt"
        self.assertEqual(atomic_write(target, "a\r\nb\n"), target.absolute())
        self.assertEqual(target.read_bytes(), b"a\r\nb\n")
        atomic_write(target, b"\x00\xff")
        self.assertEqual(target.read_bytes(), b"\x00\xff")
        atomic_write(target, "ç", encoding="latin-1")
        self.assertEqual(target.read_bytes(), b"\xe7")
        self.assertEqual(self.leftovers(target.parent), [])

    def test_a_failing_block_leaves_the_previous_file_and_no_temporary(self):
        target = self.root / "data.bin"
        target.write_bytes(b"old")
        with self.assertRaisesRegex(RuntimeError, "boom"):
            with atomic_open(target) as stream:
                stream.write(b"new and partial")
                raise RuntimeError("boom")
        self.assertEqual(target.read_bytes(), b"old")
        self.assertEqual(self.leftovers(), [])

    def test_overwrite_false_refuses_an_existing_destination(self):
        target = self.root / "keep.txt"
        target.write_text("old", encoding="utf-8")
        with self.assertRaises(FileExistsError):
            atomic_write(target, "new", overwrite=False)
        self.assertEqual(target.read_text(encoding="utf-8"), "old")
        self.assertEqual(self.leftovers(), [])
        fresh = self.root / "fresh.txt"
        atomic_write(fresh, "new", overwrite=False)
        self.assertEqual(fresh.read_text(encoding="utf-8"), "new")

    def test_sync_flushes_and_fsyncs_before_publication(self):
        target = self.root / "durable.txt"
        with mock.patch("cereja.file._atomic.os.fsync", wraps=os.fsync) as fsync:
            atomic_write(target, "x")
            self.assertEqual(fsync.call_count, 1)
            atomic_write(target, "y", sync=False)
            self.assertEqual(fsync.call_count, 1)

    def test_invalid_arguments_are_refused_before_touching_the_disk(self):
        target = self.root / "x"
        for mode in ("r", "r+", "a", "ab", "x", "xb", "rb"):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                with atomic_open(target, mode):
                    pass
        with self.assertRaises(TypeError):
            atomic_write(target, 42)
        with self.assertRaises(TypeError):
            atomic_write(target, "x", overwrite="no")
        self.assertEqual(list(self.root.iterdir()), [])

    @unittest.skipIf(os.name == "nt", "POSIX permission bits")
    def test_permissions_follow_the_umask_and_an_existing_file_keeps_its_mode(self):
        previous = os.umask(0o022)
        try:
            target = self.root / "mode.txt"
            atomic_write(target, "a")
            self.assertEqual(target.stat().st_mode & 0o777, 0o644)
            target.chmod(0o600)
            atomic_write(target, "b")
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        finally:
            os.umask(previous)

    def test_windows_publication_waits_for_a_reader_to_close_the_file(self):
        from cereja.file import _atomic
        target = self.root / "busy.txt"
        calls = []

        def replace(source, destination):
            calls.append(destination)
            if len(calls) < 3:
                raise PermissionError(13, "in use")
            return real_replace(source, destination)

        real_replace = os.replace
        with mock.patch.object(_atomic, "_WINDOWS", True), mock.patch.object(_atomic.os, "replace", replace):
            atomic_write(target, "done")
        self.assertEqual(len(calls), 3)
        self.assertEqual(target.read_text(), "done")
        self.assertEqual(self.leftovers(), [])

    def test_windows_publication_gives_up_and_cleans_up_when_the_file_stays_busy(self):
        from cereja.file import _atomic
        target = self.root / "busy.txt"
        atomic_write(target, "old")

        def replace(source, destination):
            raise PermissionError(13, "in use")

        with mock.patch.object(_atomic, "_WINDOWS", True), mock.patch.object(_atomic.os, "replace", replace), \
                mock.patch.object(_atomic, "_REPLACE_RETRY_SECONDS", 0.05):
            with self.assertRaises(PermissionError):
                atomic_write(target, "new")
        self.assertEqual(target.read_text(), "old")
        self.assertEqual(self.leftovers(), [])

    def test_readers_see_only_complete_versions(self):
        target = self.root / "shared.txt"
        versions = [b"a" * 200_000, b"b" * 300_000]
        atomic_write(target, versions[0], sync=False)
        stop = threading.Event()
        seen = set()

        def read():
            while not stop.is_set():
                seen.add(_read_bytes(target))

        reader = threading.Thread(target=read)
        reader.start()
        try:
            for index in range(200):
                atomic_write(target, versions[index % 2], sync=False)
        finally:
            stop.set()
            reader.join()
        self.assertTrue(seen)
        self.assertEqual(sorted(len(data) for data in seen - set(versions)), [], "sizes of partial files seen")


class FileLockTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.lock = Path(directory.name) / "state.lock"

    def hold_in_another_process(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        child = subprocess.Popen([sys.executable, "-c", HOLD_LOCK, str(self.lock)], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, text=True, env=env)
        self.addCleanup(child.wait, 30)
        self.addCleanup(child.stdin.close)
        self.assertEqual(child.stdout.readline().strip(), "locked")
        return child

    def test_another_process_holding_the_lock_blocks_until_it_releases(self):
        child = self.hold_in_another_process()
        with self.assertRaises(BlockingIOError):
            with file_lock(self.lock):
                pass
        started = time.monotonic()
        with self.assertRaises(BlockingIOError):
            with file_lock(self.lock, timeout=0.3):
                pass
        self.assertGreaterEqual(time.monotonic() - started, 0.3)
        child.stdin.write("release\n")
        child.stdin.flush()
        with file_lock(self.lock, timeout=10):
            pass

    def test_waiting_without_limit_gets_the_lock_when_it_is_released(self):
        child = self.hold_in_another_process()
        threading.Timer(0.3, lambda: (child.stdin.write("release\n"), child.stdin.flush())).start()
        with file_lock(self.lock, timeout=None):
            self.assertEqual(child.wait(10), 0)

    def test_the_lock_is_released_after_an_exception_and_the_file_stays(self):
        with self.assertRaisesRegex(RuntimeError, "inside"):
            with file_lock(self.lock):
                with self.assertRaises(BlockingIOError):
                    with file_lock(self.lock):
                        pass
                raise RuntimeError("inside")
        with file_lock(self.lock):
            pass
        self.assertTrue(self.lock.exists())

    def test_invalid_timeouts_are_refused(self):
        for timeout in (-1, "1", True):
            with self.subTest(timeout=timeout), self.assertRaises(ValueError):
                with file_lock(self.lock, timeout=timeout):
                    pass


class FileLockErrorTest(unittest.TestCase):
    """Only "held by someone else" is retried; other lock failures surface at once."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.lock = Path(directory.name) / "data.lock"

    def lock_failing_with(self, code):
        error = OSError(code, os.strerror(code))
        if os.name == "nt":
            import msvcrt
            return mock.patch.object(msvcrt, "locking", side_effect=error)
        import fcntl
        return mock.patch.object(fcntl, "flock", side_effect=error)

    def test_an_unsupported_lock_raises_instead_of_waiting_forever(self):
        outcome = []

        def take():
            try:
                with file_lock(self.lock, timeout=None):
                    outcome.append("locked")
            except OSError as error:
                outcome.append(error.errno)

        with self.lock_failing_with(errno.ENOLCK):
            worker = threading.Thread(target=take, daemon=True)
            worker.start()
            worker.join(5)
        self.assertFalse(worker.is_alive(), "file_lock kept waiting on an error that is not contention")
        self.assertEqual(outcome, [errno.ENOLCK])

    def test_contention_is_still_retried_until_the_timeout(self):
        busy = errno.EACCES if os.name == "nt" else errno.EWOULDBLOCK
        with self.lock_failing_with(busy) as locked:
            with self.assertRaises(BlockingIOError):
                with file_lock(self.lock, timeout=0.2):
                    pass
        self.assertGreater(locked.call_count, 1)


class FileIOSaveTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_a_failed_save_keeps_the_previous_file(self):
        target = self.root / "notes.txt"
        FileIO.create(str(target), ["first"]).save()
        file = FileIO.load(str(target))
        file.add("second")
        with mock.patch.object(type(file), "_save_fp", side_effect=RuntimeError("disk full")):
            with self.assertRaises(IOError):
                file.save(exist_ok=True)
        self.assertEqual(FileIO.load(str(target)).data, ["first"])
        self.assertEqual([p.name for p in self.root.iterdir()], ["notes.txt"])

    def test_readers_never_see_a_partial_save(self):
        target = self.root / "big.txt"
        versions = [["a" * 100] * 3000, ["b" * 100] * 2000]
        FileIO.create(str(target), versions[0]).save()
        expected = {target.read_bytes()}
        FileIO.create(str(target), versions[1]).save(exist_ok=True)
        expected.add(target.read_bytes())
        stop = threading.Event()
        seen = set()

        def read():
            while not stop.is_set():
                seen.add(_read_bytes(target))

        reader = threading.Thread(target=read)
        reader.start()
        try:
            for index in range(100):
                FileIO.create(str(target), versions[index % 2]).save(exist_ok=True)
        finally:
            stop.set()
            reader.join()
        self.assertTrue(seen)
        self.assertEqual(sorted(len(data) for data in seen - expected), [], "sizes of partial files seen")

    @unittest.skipIf(os.name == "nt", "creating symlinks needs privileges on Windows")
    def test_saving_through_a_symlink_updates_the_target(self):
        real = self.root / "real.txt"
        link = self.root / "link.txt"
        FileIO.create(str(real), ["one"]).save()
        link.symlink_to(real)
        file = FileIO.load(str(link))
        file.add("two")
        file.save(exist_ok=True)
        self.assertTrue(link.is_symlink())
        self.assertEqual(FileIO.load(str(real)).data, ["one", "two"])


if __name__ == "__main__":
    unittest.main()
