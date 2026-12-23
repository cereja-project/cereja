"""Conservative extraction of ordinary ZIP archives into new directories."""

import os
from pathlib import Path
import stat
import sys
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED, ZIP_STORED
import zlib

from cereja.system._safe_paths import new_destination, ordinary_path
from .archive import ArchiveLimits, _key, _name, _stage
from ._compress import CompressionError

_LIMITS = ArchiveLimits(max_input_bytes=64 << 20, max_member_bytes=256 << 20, max_output_bytes=512 << 20)


def _publish_directory(stage, target):
    # POSIX rename alone can silently replace another writer's empty directory.
    if os.name == "nt":
        os.rename(stage, target)
        return
    import ctypes
    libc = ctypes.CDLL(None, use_errno=True)
    src, dst = os.fsencode(stage), os.fsencode(target)
    if sys.platform == "linux" and hasattr(libc, "renameat2"):
        result = libc.renameat2(-100, src, -100, dst, 1)  # AT_FDCWD, RENAME_NOREPLACE
    elif sys.platform == "darwin" and hasattr(libc, "renamex_np"):
        result = libc.renamex_np(src, dst, 4)  # RENAME_EXCL
    else:
        raise CompressionError("Exclusive directory publication is unavailable")
    if result:
        raise OSError(ctypes.get_errno(), "Could not publish ZIP directory")


def _members(archive, limits):
    if len(archive.infolist()) > limits.max_members:
        raise CompressionError("ZIP member count exceeds the limit")
    seen = set()
    spellings = {}
    total = 0
    for info in archive.infolist():
        name = info.filename.removesuffix("/")
        parts = _name(name, limits)
        kind = stat.S_IFMT(info.external_attr >> 16)
        expected = stat.S_IFDIR if info.is_dir() else stat.S_IFREG
        if (info.orig_filename != info.filename or kind not in (0, expected)
                or info.flag_bits & 1 or info.compress_type not in (ZIP_DEFLATED, ZIP_STORED)
                or (info.is_dir() and info.file_size)):
            raise CompressionError("Unsupported ZIP member or compression method")
        for i in range(1, len(parts) + 1):
            prefix = "/".join(parts[:i])
            if spellings.setdefault(_key(prefix), prefix) != prefix:
                raise CompressionError("Conflicting ZIP paths")
        if _key(name) in seen:
            raise CompressionError("Duplicate ZIP member")
        seen.add(_key(name))
        total += info.file_size
        if info.file_size > limits.max_member_bytes or total > limits.max_output_bytes:
            raise CompressionError("ZIP expanded size exceeds the limit")
        yield info, parts


def extract_zip(path, destination, limits=_LIMITS):
    """Check each entry and CRC in a private sibling before exclusive publication."""
    try:
        source = ordinary_path(path)
        target = new_destination(destination)
        if source.stat().st_size > limits.max_input_bytes:
            raise CompressionError("ZIP input exceeds the size limit")
        with _stage(target) as stage, ZipFile(source) as archive:
            root = stage / "result"
            root.mkdir()
            for info, parts in _members(archive, limits):
                member = root.joinpath(*parts)
                with archive.open(info) as data:
                    if info.is_dir():
                        if data.read(1):
                            raise CompressionError("Unexpected ZIP directory data")
                        member.mkdir(parents=True, exist_ok=True)
                        continue
                    member.parent.mkdir(parents=True, exist_ok=True)
                    with member.open("xb") as output:
                        while chunk := data.read(65536):
                            output.write(chunk)
                        if output.tell() != info.file_size:
                            raise CompressionError("Incomplete ZIP member")
                        output.flush()
                        os.fsync(output.fileno())
            _publish_directory(root, target)
        return str(target)
    except (BadZipFile, OSError, ValueError, RuntimeError, EOFError, zlib.error):
        raise CompressionError("Invalid ZIP, unsafe path or unavailable destination") from None
