"""Atomic file publication and an interprocess file lock, using only the standard library."""

from contextlib import contextmanager
import errno
import os
from pathlib import Path
import secrets
import time

__all__ = ["atomic_open", "atomic_write", "file_lock"]

_POLL_SECONDS = 0.05
_REPLACE_RETRY_SECONDS = 2.0
_WINDOWS = os.name == "nt"


def _replace(source, destination):
    """``os.replace``, retried briefly on Windows while another process holds ``destination`` open.

    Windows refuses to replace a file that a reader opened without delete sharing, which is
    what Python's ``open`` does. Such readers finish quickly, so a short bounded retry keeps
    the rename atomic instead of failing; the last ``PermissionError`` is raised if it never
    becomes free. Other platforms replace open files directly and are not retried.
    """
    if not _WINDOWS:
        os.replace(source, destination)
        return
    deadline = time.monotonic() + _REPLACE_RETRY_SECONDS
    delay = 0.001
    while True:
        try:
            os.replace(source, destination)
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(delay)
            delay = min(delay * 2, _POLL_SECONDS)


def _create_temporary(destination):
    """Create the temporary sibling with the permissions a plain ``open`` would give."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0)
    for _ in range(100):
        temporary = destination.with_name(f".{destination.name}.{secrets.token_hex(6)}.tmp")
        try:
            descriptor = os.open(temporary, flags, 0o666)  # the umask applies, as for open()
        except FileExistsError:
            continue
        if os.name != "nt" and destination.exists():
            try:
                os.chmod(descriptor, destination.stat().st_mode & 0o7777)  # keep an existing file's mode
            except BaseException:
                os.close(descriptor)
                os.unlink(temporary)
                raise
        return descriptor, str(temporary)
    raise FileExistsError(errno.EEXIST, "could not create a unique temporary file", str(destination.parent))


@contextmanager
def atomic_open(path, mode="wb", *, overwrite=True, sync=True, **open_kwargs):
    """Open a temporary file beside ``path`` and publish it there only if the block succeeds.

    Readers see either the previous file or the complete new one, never a partial write.
    The temporary file lives in the destination directory, so publication is a rename on
    the same filesystem. If the block raises, the temporary file is removed and ``path``
    is left as it was.

    :param path: destination file; missing parent directories are created.
    :param mode: a ``"w"`` mode such as ``"w"``, ``"wb"`` or ``"w+"``; append, read and
        exclusive modes are refused because the new file always starts empty. Use
        ``overwrite=False`` to refuse an existing destination.
    :param overwrite: when False, publication fails with ``FileExistsError`` if ``path``
        already exists, checked atomically at publication time with a hard link.
    :param sync: flush and ``fsync`` the file before publication, so the data is durable
        once the rename is visible. Directory entries are not synced.
    :param open_kwargs: passed to :func:`open`, for example ``encoding`` or ``newline``.
    :raises ValueError: for a mode that does not write a new file.
    :raises PermissionError: on Windows, if another process keeps ``path`` open for about
        two seconds; publication is retried until then. A reader on Windows can also get a
        brief ``PermissionError`` while the rename happens, and should retry its open.
    """
    if type(overwrite) is not bool or type(sync) is not bool:
        raise TypeError("overwrite and sync must be bool")
    if not isinstance(mode, str) or "w" not in mode or set(mode) & set("rax"):
        raise ValueError(f"atomic_open needs a write mode such as 'w' or 'wb', not {mode!r}")
    destination = Path(path).absolute()
    destination.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = _create_temporary(destination)
    try:
        try:
            stream = open(descriptor, mode, **open_kwargs)
        except BaseException:
            os.close(descriptor)
            raise
        with stream:
            yield stream
            if sync:
                stream.flush()
                os.fsync(stream.fileno())
        if overwrite:
            _replace(temporary, destination)
        else:
            os.link(temporary, destination)
    finally:
        if os.path.lexists(temporary):
            os.unlink(temporary)


def atomic_write(path, data, *, overwrite=True, sync=True, encoding="utf-8"):
    """Write ``data`` to ``path`` atomically and return the absolute destination.

    ``bytes`` are written as is; ``str`` is encoded with ``encoding`` and newlines are
    not translated. See :func:`atomic_open` for ``overwrite`` and ``sync``.
    """
    if isinstance(data, str):
        mode, options = "w", {"encoding": encoding, "newline": ""}
    elif isinstance(data, (bytes, bytearray, memoryview)):
        mode, options = "wb", {}
    else:
        raise TypeError(f"data must be str or bytes, not {type(data).__name__}")
    with atomic_open(path, mode, overwrite=overwrite, sync=sync, **options) as stream:
        stream.write(data)
    return Path(path).absolute()


# errno values that mean "another holder has the lock"; anything else is a real failure.
_BUSY = frozenset(code for code in (getattr(errno, name, None) for name in
                                    ("EAGAIN", "EWOULDBLOCK", "EACCES", "EDEADLK", "EDEADLOCK"))
                  if code is not None)


def _try_lock(stream):
    """Try once to take the lock: True when taken, False when another holder has it.

    Other errors, such as ``ENOLCK`` on a filesystem without locks, are raised, so a
    caller waiting with ``timeout=None`` fails at once instead of waiting forever.
    """
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        if error.errno in _BUSY:
            return False
        raise
    return True


def _unlock(stream):
    stream.seek(0)
    if os.name == "nt":
        import msvcrt
        msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl
        fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


@contextmanager
def file_lock(path, *, timeout=0.0):
    """Hold an exclusive lock on ``path`` across processes until the block ends.

    Uses ``fcntl.flock`` on POSIX and ``msvcrt.locking`` on Windows. The lock is advisory:
    it only excludes other code that takes the same lock. It is released when the block
    ends, including on an exception, and by the operating system if the process dies.
    The lock file is created if missing and is left in place afterwards, because deleting
    it would let two processes lock different files under the same name.

    :param path: the lock file, usually a sibling of the data it protects.
    :param timeout: seconds to wait for another holder; ``0`` tries once and ``None``
        waits without limit.
    :raises BlockingIOError: when the lock is still held by someone else after ``timeout``.
    :raises OSError: when the operating system cannot lock the file at all, for example
        ``ENOLCK`` on a network filesystem without lock support.
    """
    if timeout is not None and (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
                                or timeout < 0):
        raise ValueError("timeout must be None or a non-negative number of seconds")
    lock_path = Path(path)
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as stream:
        # Windows locks a byte range, so the file needs at least one byte.
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"\0")
            stream.flush()
        stream.seek(0)
        deadline = None if timeout is None else time.monotonic() + timeout
        while not _try_lock(stream):
            if deadline is not None and time.monotonic() >= deadline:
                raise BlockingIOError(errno.EWOULDBLOCK, "file is locked by another holder", str(lock_path))
            time.sleep(_POLL_SECONDS)
        try:
            yield
        finally:
            _unlock(stream)
