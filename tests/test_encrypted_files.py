"""Public authenticated range contracts with synthetic input only."""

from dataclasses import replace
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from cereja.hashtools import encrypted_files as ef

B = ef.BLOCK_SIZE


class ImportTests(unittest.TestCase):
    def test_optional_provider_is_lazy_and_required(self):
        subprocess.run([sys.executable, "-S", "-c", """
import sys
import cereja
assert 'cereja.hashtools.encrypted_files' not in sys.modules
from cereja.hashtools import encrypted_files as ef
assert cereja.encrypted_files is ef
assert 'nacl' not in sys.modules
try:
    ef.seal(bytes(1), ef.new_key(), ef.Context(bytes(1), bytes(1), bytes(1)))
except ef.ProviderError as exc:
    assert 'cereja[crypto]' in str(exc)
else:
    raise AssertionError("provider required")
"""], cwd=Path(__file__).resolve().parents[1], check=True)


@unittest.skipUnless(importlib.util.find_spec("nacl"), "requires optional provider")
class RangeTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "payload"
        self.key = ef.new_key()
        self.identity = ef.Context(b"object", b"revision", b"video", b"private-metadata")

    def writer(self, **options):
        return ef.writer(self.path, self.key, self.identity, **options)

    def reader(self):
        return ef.reader(self.path, self.key, self.identity)

    def save(self, data):
        with self.writer(expected_size=len(data), overwrite=True) as out:
            for part in (b"", data[:7], data[7:100], data[100:]):
                self.assertEqual(out.write(part), len(part))
            out.finalize()

    def test_v1_interoperability(self):
        # Synthetic vector produced directly with libsodium bindings.
        raw = bytes.fromhex(
            "434a46494c453031000102030405060708090a0b0c0d0e0f6828258a4001cdc0"
            "82985d7f7f35bd0690a5934177e5db7ea1938fecdd5f35a3cc79351fa8fc5b5801d71a"
        )
        self.key = bytes(range(32))
        self.path.write_bytes(raw)
        with self.reader() as source:
            self.assertEqual(source.read(0, 3), b"abc")
        with patch.object(ef.secrets, "token_bytes", return_value=bytes(range(16))):
            self.save(b"abc")
        self.assertEqual(self.path.read_bytes(), raw)

    def test_tail_io_is_bounded(self):
        self.save(bytes(9 * B))
        with patch.object(ef, "_read", wraps=ef._read) as reads:
            with self.reader() as source:
                self.assertEqual(source.read(source.size - 4, 4), bytes(4))
            self.assertEqual([call.args[1] for call in reads.call_args_list], [48, B + 16])

    def test_boundaries_and_eof(self):
        for size in (0, 1, B - 1, B, B + 1, 3 * B + 11):
            data = os.urandom(size)
            self.save(data)
            with self.subTest(size=size), self.reader() as source:
                self.assertEqual(source.size, size)
                source.verify()
                for pos in (size, size + 1, max(0, size - 7), B - 1, 0, size // 2):
                    for length in (0, 1, 31, size + 10):
                        self.assertEqual(source.read(pos, length), data[pos:pos + length])
                for bad in (-1, False, 0.5):
                    with self.assertRaises(ValueError):
                        source.read(bad, 1)
                    with self.assertRaises(ValueError):
                        source.read(1, bad)

    def test_wrong_key_and_context(self):
        self.save(b"private")
        record = ef.seal(b"private", self.key, self.identity)
        self.assertEqual(ef.unseal(record, self.key, self.identity), b"private")
        for field in ("object_id", "revision", "purpose", "metadata", "key"):
            key = ef.new_key() if field == "key" else self.key
            identity = self.identity if field == "key" else replace(self.identity, **{field: b"changed"})
            with self.assertRaises(ef.CredentialError) as caught:
                with ef.reader(self.path, key, identity):
                    self.fail()
            self.assertNotIn("private", repr(caught.exception) + repr(identity))
            with self.assertRaises(ef.CredentialError):
                ef.unseal(record, key, identity)
        with self.assertRaises(ef.IntegrityError):
            ef.unseal(record[:-1], self.key, self.identity)

    def test_tamper_and_order(self):
        self.save(b"a" * B + b"b" * B)
        original = self.path.read_bytes()
        stride = B + 16
        self.path.write_bytes(original[:48] + original[-stride:] + original[48:48 + stride])
        with self.reader() as source, self.assertRaises(ef.IntegrityError):
            source.read(0, 1)
        self.path.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
        with self.reader() as source:
            self.assertEqual(source.read(0, 1), b"a")
            received = []
            with self.assertRaises(ef.IntegrityError):
                received.extend(source.iter_range(B - 1, 2))
            self.assertEqual(received, [b"a"])
            with self.assertRaises(ef.IntegrityError):
                source.read(B - 1, 2)
            with self.assertRaises(ef.IntegrityError):
                source.verify()

    def test_header_and_completion(self):
        self.save(b"test")
        raw = self.path.read_bytes()
        for data, error in (
            (raw[:20], ef.IncompleteError), (bytes(48), ef.IncompleteError),
            (raw[:-1], ef.IncompleteError), (raw + b"x", ef.IntegrityError),
            (b"!" + raw[1:], ef.FormatError),
            (raw[:24] + bytes([raw[24] ^ 1]) + raw[25:], ef.CredentialError),
        ):
            self.path.write_bytes(data)
            with self.assertRaises(error), self.reader():
                self.fail()

    def test_abort_and_atomicity(self):
        self.path.write_bytes(b"old")
        for error in (KeyboardInterrupt, RuntimeError, OSError):
            with self.assertRaises(error), self.writer(overwrite=True) as out:
                out.write(b"private" * B)
                out.finalize()
                self.assertEqual(self.path.read_bytes(), b"old")
                raise error
        with self.writer(overwrite=True) as out:
            out.write(b"unpublished" * B)
            out.cancel()
        with self.assertRaises(ef.IncompleteError), self.writer(overwrite=True):
            pass
        with self.assertRaises(ef.IncompleteError), self.writer(overwrite=True, expected_size=1) as out:
            out.finalize()
        with self.assertRaises(ValueError), self.writer(overwrite=True, expected_size=0) as out:
            out.write(b"x")
        self.assert_old_only()

    def assert_old_only(self):
        self.assertEqual(self.path.read_bytes(), b"old")
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_write_and_commit_failures(self):
        self.path.write_bytes(b"old")
        for operation in ("fsync", "replace"):
            with patch.object(os, operation, side_effect=OSError), self.assertRaises(ef.StorageError):
                self.save(b"data")
            self.assert_old_only()
        with self.assertRaises(ef.IncompleteError), self.writer(overwrite=True) as out:
            out.write(b"private!" * (B // 8))
            out._stream.flush()
            temp, = self.path.parent.glob("*.tmp")
            self.assertNotIn(b"private!", temp.read_bytes())
            with self.assertRaises(ef.IncompleteError), ef.reader(temp, self.key, self.identity):
                self.fail()
            with patch.object(out._stream, "write", side_effect=OSError(28, "private")):
                with self.assertRaises(ef.StorageError) as caught:
                    out.write(bytes(B))
                self.assertNotIn("private", str(caught.exception))
            with self.assertRaises(ValueError):
                out.finalize()
        self.assert_old_only()

    def test_cleanup_error_is_sanitized(self):
        self.path.write_bytes(b"old")
        with patch.object(os, "unlink", side_effect=OSError(5, "private-path")):
            with self.assertRaises(ef.StorageError) as caught, self.writer(overwrite=True) as out:
                out.cancel()
        self.assertNotIn("private-path", str(caught.exception))
        self.assertEqual(self.path.read_bytes(), b"old")

    def test_publication_race_and_aliases(self):
        with self.assertRaises(ef.StorageError), self.writer() as out:
            self.path.write_bytes(b"old")
            out.finalize()
        with self.assertRaises(ef.StorageError), self.writer():
            self.fail()
        self.assert_old_only()
        os.link(self.path, self.path.with_suffix(".alias"))
        with self.assertRaises(ef.StorageError), self.writer(overwrite=True):
            self.fail()

    def test_password_rotation(self):
        old, new = os.urandom(20), os.urandom(20)
        vault = replace(self.identity, purpose=b"key")
        envelope = ef.wrap_key(self.key, old, vault)
        self.assertNotEqual(ef.wrap_key(self.key, old, vault)[8:24], envelope[8:24])
        self.save(b"data")
        original = self.path.read_bytes()
        changed = ef.change_password(envelope, old, new, vault)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(ef.unwrap_key(changed, new, vault), self.key)
        for candidate, password, context in ((changed, old, vault), (envelope, new, vault),
                                             (changed, new, self.identity)):
            with self.assertRaises(ef.CredentialError):
                ef.unwrap_key(candidate, password, context)

    @unittest.skipUnless(os.getenv("CEREJA_LARGE_TEST") == "1", "requires 3 GiB of scratch space")
    def test_multi_gib(self):
        size = (2 << 30) + 31
        block = bytes(range(256)) * (B // 256)
        with self.writer(expected_size=size) as out:
            for _ in range(size // B):
                out.write(block)
            out.write(block[:31])
            out.finalize()
        with self.reader() as source:
            self.assertEqual(source.size, size)
            for pos in (size - 40, 0, size // 2, B - 20):
                expected = bytes(i % 256 for i in range(pos, min(size, pos + 50)))
                self.assertEqual(source.read(pos, 50), expected)
            source.verify()
