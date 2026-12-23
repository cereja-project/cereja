"""Authenticated range files and separate password envelopes. See the v1 format guide."""

from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import os
from pathlib import Path
import secrets
from typing import BinaryIO

from cereja.file import atomic_open
from ._crypto import CryptoError

__all__ = [
    "encrypt_files", "decrypt_files", "BLOCK_SIZE", "Context", "Writer", "Reader", "writer", "reader", "new_key",
    "seal", "unseal", "wrap_key", "unwrap_key", "change_password",
    "CredentialError", "FormatError", "IncompleteError", "IntegrityError",
    "ProviderError", "StorageError",
]

BLOCK_SIZE = 256 * 1024
_FILE = b"CJFILE01"
_RECORD = b"CJRECD01"
_ENVELOPE = b"CJWRAP01"
_TAG = 16
_HEADER = 8 + 16 + 8 + _TAG
_MAX_SIZE = (1 << 60) - 1


class IntegrityError(CryptoError):
    """Authentication or structural validation failed."""


class CredentialError(IntegrityError):
    """Wrong credential, wrong context or damaged authentication data."""


class IncompleteError(IntegrityError):
    """A file, record or write is incomplete."""


class FormatError(CryptoError):
    """Unknown format or version."""


class ProviderError(CryptoError):
    """The optional provider is unavailable or could not perform an operation."""


class StorageError(CryptoError):
    """A filesystem operation failed or a destination was refused."""


def _provider():
    try:
        from nacl import bindings, exceptions, pwhash
        return bindings, exceptions, pwhash
    except (ImportError, OSError):
        raise ProviderError("Install cereja[crypto] with a working PyNaCl provider") from None


def _binary(value: bytes) -> bytes:
    if type(value) is not bytes:
        raise TypeError("Expected bytes")
    return value


def _number(value: int) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("Expected a non-negative integer")
    return value


def _u64(value: int) -> bytes:
    return value.to_bytes(8, "big")


@dataclass(frozen=True, repr=False, slots=True)
class Context:
    """Trusted external identity. All fields are bytes and must match exactly."""

    object_id: bytes
    revision: bytes
    purpose: bytes
    metadata: bytes = b""

    def __post_init__(self):
        if not all(_binary(item) for item in (self.object_id, self.revision, self.purpose)):
            raise ValueError("Identity, revision and purpose must be nonempty")
        _binary(self.metadata)

    def _aad(self, domain: bytes) -> bytes:
        digest = sha256()
        for item in (self.object_id, self.revision, self.purpose, self.metadata):
            digest.update(_u64(len(item)))
            digest.update(item)
        return domain + digest.digest()


def new_key() -> bytes:
    """Generate a random binary master key. Keep the result secret."""
    return secrets.token_bytes(32)


def _key(key: bytes) -> bytes:
    if len(_binary(key)) != 32:
        raise CredentialError("Expected a 32-byte key")
    return key


def _encrypt(key, nonce, data, aad):
    bindings, _, _ = _provider()
    try:
        return bindings.crypto_aead_xchacha20poly1305_ietf_encrypt(data, aad, nonce, key)
    except Exception:
        raise ProviderError("Encryption failed") from None


def _decrypt(key, nonce, data, aad, error=CredentialError):
    bindings, exceptions, _ = _provider()
    try:
        return bindings.crypto_aead_xchacha20poly1305_ietf_decrypt(data, aad, nonce, key)
    except exceptions.CryptoError:
        raise error("Authentication failed") from None
    except Exception:
        raise ProviderError("Decryption failed") from None


def _check(data, magic, minimum):
    if len(_binary(data)) < minimum:
        raise IncompleteError("Missing encrypted data")
    if not data.startswith(magic):
        raise FormatError("Unsupported encrypted format")


def seal(data: bytes, key: bytes, context: Context) -> bytes:
    """Encrypt a small in-memory record."""
    nonce = secrets.token_bytes(24)
    return _RECORD + nonce + _encrypt(_key(key), nonce, _binary(data), context._aad(_RECORD))


def unseal(record: bytes, key: bytes, context: Context) -> bytes:
    """Verify and decrypt a complete in-memory record."""
    _check(record, _RECORD, 32 + _TAG)
    return _decrypt(_key(key), record[8:32], record[32:], context._aad(_RECORD))


def _derive(password, salt):
    if not _binary(password):
        raise CredentialError("A nonempty password is required")
    _, _, pwhash = _provider()
    try:
        return pwhash.argon2id.kdf(32, password, salt, opslimit=3, memlimit=64 * 1024**2)
    except Exception:
        raise ProviderError("Password derivation failed") from None


def wrap_key(key: bytes, password: bytes, context: Context) -> bytes:
    """Protect a random master key with a fresh salt and nonce."""
    _key(key)
    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(24)
    return _ENVELOPE + salt + nonce + _encrypt(
        _derive(password, salt), nonce, key, context._aad(_ENVELOPE) + salt
    )


def unwrap_key(envelope: bytes, password: bytes, context: Context) -> bytes:
    """Recover an authenticated master key."""
    _check(envelope, _ENVELOPE, 96)
    if len(envelope) != 96:
        raise FormatError("Unexpected envelope length")
    salt = envelope[8:24]
    return _decrypt(_derive(password, salt), envelope[24:48], envelope[48:], context._aad(_ENVELOPE) + salt)


def change_password(envelope: bytes, old_password: bytes, new_password: bytes, context: Context) -> bytes:
    """Return a new envelope. The caller atomically replaces the stored envelope."""
    return wrap_key(unwrap_key(envelope, old_password, context), new_password, context)


def _store(stream, data):
    if stream.write(data) != len(data):
        raise StorageError("Short encrypted write")


class Writer:
    """Single-owner writer obtained from writer(). Never copy or share it."""

    def __init__(self, stream, key, aad, expected_size):
        self._stream = stream
        self._key = key
        self._aad = aad
        self._expected = expected_size
        self._prefix = secrets.token_bytes(16)
        self._buffer = bytearray()
        self._size = 0
        self._index = 0
        self._state = "open"
        self._base = stream.tell()
        _store(stream, bytes(_HEADER))

    def __reduce__(self):
        raise TypeError("Cannot copy an encrypted writer")

    def _flush(self):
        self._index += 1
        nonce = self._prefix + _u64(self._index)
        _store(self._stream, _encrypt(self._key, nonce, bytes(self._buffer), self._aad))
        self._buffer.clear()

    def _require_open(self):
        if self._state != "open":
            raise ValueError("Writer is no longer open")

    def write(self, data: bytes) -> int:
        """Accept any number of bytes, buffering at most one pending block."""
        self._require_open()
        self._state = "failed"
        self._size += len(_binary(data))
        if self._size > _MAX_SIZE or (self._expected is not None and self._size > self._expected):
            raise ValueError("Input exceeds the allowed size")
        pos = 0
        try:
            while pos < len(data):
                end = min(len(data), pos + BLOCK_SIZE - len(self._buffer))
                self._buffer.extend(data[pos:end])
                pos = end
                if len(self._buffer) == BLOCK_SIZE:
                    self._flush()
        except OSError:
            raise StorageError("Encrypted write failed") from None
        self._state = "open"
        return pos

    def finalize(self) -> None:
        """Request publication on clean context exit."""
        self._require_open()
        if self._expected is not None and self._size != self._expected:
            self._state = "failed"
            raise IncompleteError("Expected size was not reached")
        self._state = "ready"

    def cancel(self) -> None:
        """Discard the pending write, including a request to finalize."""
        if self._state != "closed":
            self._state = "cancelled"

    def _commit(self):
        if self._state != "ready":
            raise IncompleteError("Writer was not finalized")
        self._state = "closed"
        if self._buffer:
            self._flush()
        self._stream.seek(self._base)
        length = _encrypt(self._key, self._prefix + _u64(0), _u64(self._size), self._aad)
        _store(self._stream, _FILE + self._prefix + length)


class _Cancelled(Exception):
    pass


def _destination(path, overwrite):
    if path.is_symlink() or (path.exists() and (
            not overwrite or not path.is_file() or path.stat().st_nlink != 1)):
        raise StorageError("Destination exists or is unsafe")


@contextmanager
def _storage():
    try:
        yield
    except OSError:
        raise StorageError("Encrypted file operation failed") from None


@contextmanager
def writer(path: str | os.PathLike, key: bytes, context: Context, *,
           expected_size: int | None = None, overwrite: bool = False) -> Iterator[Writer]:
    """Publish only after finalize() and successful exit. Cancel or raise to abort."""
    with _file_writer(path, key, context, expected_size, overwrite, b"") as sink:
        yield sink


@contextmanager
def _file_writer(path, key, context, expected_size, overwrite, prefix):
    _provider()
    _key(key)
    if expected_size is not None and _number(expected_size) > _MAX_SIZE:
        raise ValueError("Expected size exceeds the format limit")
    if type(overwrite) is not bool:
        raise TypeError('overwrite must be bool')
    destination = Path(path).absolute()
    caller_error = None
    try:
        _destination(destination, overwrite)
        with atomic_open(destination, overwrite=overwrite) as stream:
            if prefix:
                _store(stream, prefix)
            sink = Writer(stream, key, context._aad(_FILE), expected_size)
            try:
                try:
                    yield sink
                except OSError as error:
                    caller_error = error
                    raise
                if sink._state == "cancelled":
                    raise _Cancelled
                _destination(destination, overwrite)
                sink._commit()
            finally:
                sink._state = "closed"
                sink._buffer.clear()
                sink._key = None
    except _Cancelled:
        pass
    except OSError as error:
        if error is caller_error:
            raise
        raise StorageError("Encrypted file operation failed") from None


def _read(stream, count):
    data = stream.read(count)
    if len(data) != count:
        raise IncompleteError("Truncated encrypted file")
    return data


class Reader:
    """Single-owner range reader obtained from reader()."""

    def __init__(self, stream: BinaryIO, key: bytes, aad: bytes):
        self._stream = stream
        self._key = key
        self._aad = aad
        self._base = stream.tell()
        header = _read(stream, _HEADER)
        if header == bytes(_HEADER):
            raise IncompleteError("Unfinished encrypted file")
        _check(header, _FILE, _HEADER)
        self._prefix = header[8:24]
        self._size = int.from_bytes(_decrypt(key, self._prefix + _u64(0), header[24:], aad), "big")
        if self._size > _MAX_SIZE:
            raise FormatError("Unsupported file size")
        blocks = (self._size + BLOCK_SIZE - 1) // BLOCK_SIZE
        expected = self._base + _HEADER + self._size + blocks * _TAG
        actual = os.fstat(stream.fileno()).st_size
        if actual < expected:
            raise IncompleteError("Truncated encrypted file")
        if actual > expected:
            raise IntegrityError("Unexpected trailing data")

    @property
    def size(self) -> int:
        """Authenticated logical length in bytes."""
        return self._size

    def iter_range(self, offset: int, length: int) -> Iterator[bytes]:
        """Yield only verified slices. Clip at EOF, rejecting negative arguments."""
        end = min(self.size, _number(offset) + _number(length))
        while offset < end:
            index, start = divmod(offset, BLOCK_SIZE)
            count = min(BLOCK_SIZE, self.size - index * BLOCK_SIZE)
            with _storage():
                self._stream.seek(self._base + _HEADER + index * (BLOCK_SIZE + _TAG))
                encrypted = _read(self._stream, count + _TAG)
            nonce = self._prefix + _u64(index + 1)
            block = _decrypt(self._key, nonce, encrypted, self._aad, IntegrityError)
            part = block[start:start + end - offset]
            offset += len(part)
            yield part

    def read(self, offset: int, length: int) -> bytes:
        """Collect a range in memory. Use iter_range for large requests."""
        return b"".join(self.iter_range(offset, length))

    def verify(self) -> None:
        """Authenticate every payload block without collecting the file."""
        for _ in self.iter_range(0, self.size):
            pass


@contextmanager
def reader(path: str | os.PathLike, key: bytes, context: Context) -> Iterator[Reader]:
    """Open a stable regular file and authenticate its identity, completion and size."""
    _provider()
    with _storage():
        stream = open(path, "rb", buffering=0)
        try:
            source = Reader(stream, _key(key), context._aad(_FILE))
        except BaseException:
            stream.close()
            raise
    try:
        yield source
    finally:
        source._key = None
        with _storage():
            stream.close()


_BUNDLE = b"CJZIP001"
_VAULT = Context(_BUNDLE, b"1", b"master-key")
_ZIP = Context(_BUNDLE, b"1", b"zip")


class _ZipSink:
    """Expose only the non-seekable output interface used by zipfile."""

    def __init__(self, sink):
        self.write = sink.write

    def flush(self):
        pass


def encrypt_files(paths: Iterable[str | os.PathLike], password: bytes,
                  output_path: str | os.PathLike, *, overwrite: bool = False) -> str:
    """Stream selected regular files into one password-protected ZIP bundle."""
    from zipfile import ZipFile, ZIP_DEFLATED
    from cereja.system._safe_paths import ordinary_path
    from .archive import _name, _key as normalize, ArchiveLimits
    from ._crypto import _check_destination

    if isinstance(paths, (str, bytes, os.PathLike)):
        raise TypeError("Expected an iterable of file paths")
    target = Path(output_path).absolute()
    members = {}
    limits = ArchiveLimits()
    with _storage():
        for item in paths:
            source = ordinary_path(item)
            _check_destination(source, target, overwrite)
            _name(source.name, limits)
            name = normalize(source.name)
            if name in members or len(members) >= limits.max_members:
                raise ValueError("Duplicate file name or too many files")
            members[name] = source
        if not members:
            raise ValueError("At least one file is required")
        key = new_key()
        prefix = _BUNDLE + wrap_key(key, password, _VAULT)
        with _file_writer(target, key, _ZIP, None, overwrite, prefix) as sink:
            with ZipFile(_ZipSink(sink), "w", compression=ZIP_DEFLATED) as archive:
                for source in members.values():
                    before = source.stat()
                    archive.write(source, source.name)
                    after = source.stat()
                    if (not os.path.samestat(before, after) or before.st_size != after.st_size
                            or before.st_mtime_ns != after.st_mtime_ns):
                        raise StorageError("Input changed during compression")
            sink.finalize()
    return os.fspath(output_path)


def decrypt_files(path: str | os.PathLike, password: bytes,
                  output_path: str | os.PathLike, *, overwrite: bool = False) -> str:
    """Recover a standard ZIP from an encrypted bundle without extracting members."""
    from ._crypto import _check_destination

    target = Path(output_path).absolute()
    with _storage():
        _check_destination(path, target, overwrite)
        _destination(target, overwrite)
        with open(path, "rb", buffering=0) as stream:
            _check(_read(stream, 8), _BUNDLE, 8)
            key = unwrap_key(_read(stream, 96), password, _VAULT)
            source = Reader(stream, key, _ZIP._aad(_FILE))
            source.verify()
            with atomic_open(target, overwrite=overwrite) as output:
                for block in source.iter_range(0, source.size):
                    _store(output, block)
                _check_destination(path, target, overwrite)
                _destination(target, overwrite)
    return os.fspath(output_path)
