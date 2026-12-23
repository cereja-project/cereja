"""ZIP and encrypted bundle integration through the public CLI."""

from contextlib import redirect_stderr, redirect_stdout
from importlib.util import find_spec
import io
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

from cereja.cli import main


class ZipTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.path = self.root / "data.zip"
        self.target = self.root / "data"

    def cli(self, *args, expected=0, password="synthetic"):
        with patch("getpass.getpass", return_value=password), redirect_stdout(io.StringIO()), redirect_stderr(
                io.StringIO()) as errors:
            self.assertEqual(main(list(map(str, args))), expected, errors.getvalue())
            self.assertNotIn(password, errors.getvalue())

    def test_standard_zip(self):
        with ZipFile(self.path, "w", ZIP_DEFLATED) as archive:
            archive.writestr("folder/message.txt", b"hello")
            archive.writestr("empty/", b"")
        self.cli("decompress", self.path)
        self.assertEqual((self.target / "folder/message.txt").read_bytes(), b"hello")
        self.assertTrue((self.target / "empty").is_dir())
        self.cli("decompress", self.path, "--force", expected=1)

    def test_invalid_members_leave_no_output(self):
        link = ZipInfo("link")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        for bad in (link, "../escape", "/outside", "AUX", "A.txt", "a.txt/child"):
            with self.subTest(name=bad), ZipFile(self.path, "w") as archive:
                archive.writestr("a.txt", b"hello")
                archive.writestr(bad, b"bad")
            self.cli("decompress", self.path, expected=1)
            self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_legacy_custom_suffix(self):
        original = self.root / "original"
        original.write_bytes(b"example")
        self.cli("compress", original, "-o", self.path)
        self.cli("decompress", self.path, "-o", self.target)
        self.assertEqual(self.target.read_bytes(), original.read_bytes())

    @unittest.skipUnless(find_spec("nacl"), "requires optional provider")
    def test_default_names(self):
        first, second = self.root / "a", self.root / "b"
        first.write_bytes(b"a")
        second.write_bytes(b"b")
        self.cli("encrypt", first, second)
        self.cli("decrypt", self.root / "a.bundle.zip.enc")
        self.cli("decompress", self.root / "a.bundle.zip")
        self.assertEqual((self.root / "a.bundle/b").read_bytes(), b"b")

    def test_zip_limits_and_corruption(self):
        from cereja.hashtools import CompressionError
        from cereja.hashtools._zip import extract_zip
        from cereja.hashtools.archive import ArchiveLimits
        with ZipFile(self.path, "w") as archive:
            archive.writestr("a", b"message")
        with self.assertRaises(CompressionError):
            extract_zip(self.path, self.target, ArchiveLimits(max_output_bytes=6))
        self.path.write_bytes(self.path.read_bytes().replace(b"message", b"damaged"))
        self.cli("decompress", self.path, expected=1)
        self.assertFalse(self.target.exists())

    @unittest.skipUnless(find_spec("nacl"), "requires optional provider")
    def test_encrypted_bundle(self):
        first, second = self.root / "a", self.root / "b"
        first.write_bytes(b"private-value" * 50000)
        second.write_bytes(b"")
        bundle = self.root / "data.zip.enc"
        self.cli("encrypt", first, second, "-o", bundle)
        self.assertNotIn(b"private-value", bundle.read_bytes())
        self.cli("decrypt", bundle, expected=1, password="incorrect")
        self.assertFalse(self.path.exists())
        self.cli("decrypt", bundle)
        self.cli("decompress", self.path)
        self.assertEqual((self.target / "a").read_bytes(), first.read_bytes())
        self.assertEqual((self.target / "b").read_bytes(), b"")
        original = self.path.read_bytes()
        raw = bundle.read_bytes()
        bundle.write_bytes(raw[:-1] + bytes([raw[-1] ^ 1]))
        self.cli("decrypt", bundle, "--force", expected=1)
        self.assertEqual(self.path.read_bytes(), original)
        self.cli("encrypt", first, first, "-o", bundle, "--force", expected=1)
        self.cli("encrypt", first, second, "-o", first, "--force", expected=1)
        self.assertEqual(first.read_bytes(), b"private-value" * 50000)
