# Files and Paths

Cereja includes convenience wrappers for file and path operations. Use them when you want a compact interface around
common filesystem tasks without adding third-party dependencies.

## Create and Save Files

```python
from cereja.file import FileIO

file = FileIO.create("./example.txt", ["first line", "second line"])
file.add("third line")
file.save()
```

`FileIO` keeps file data in memory until `save()` is called. `save()` writes a
temporary file in the same directory and renames it over the destination, so a
reader sees the previous file or the complete new one, never a partial write.
Saving through a symlink updates the file it points to.

## Atomic Writes and File Locks

```python
from cereja.file import atomic_open, atomic_write, file_lock

atomic_write("./state.json", '{"count": 1}\n')

with atomic_open("./report.csv", "w", encoding="utf-8", newline="") as stream:
    stream.write("name,total\n")

with file_lock("./state.lock", timeout=5):
    ...  # only one process at a time runs this block
```

`atomic_write()` and `atomic_open()` publish only when writing succeeds; if the
block raises, the destination is unchanged and the temporary file is removed.
They flush and `fsync` the file first unless `sync=False`. `overwrite=False`
refuses an existing destination with `FileExistsError`. A new file gets the same
permissions as `open()` would give, and an overwritten file keeps its mode.

`file_lock()` takes an exclusive, advisory lock with `fcntl.flock` on POSIX and
`msvcrt.locking` on Windows. It only excludes code that takes the same lock.
`timeout=0` (the default) tries once, a number waits up to that many seconds and
`None` waits without limit; a lock still held raises `BlockingIOError`. The lock
file stays on disk afterwards. All three use only the standard library.

## Load Files

```python
from cereja.file import FileIO

file = FileIO.load("./example.txt")
print(file.data)

file.add("new line")
file.save(exist_ok=True)
```

`FileIO.load()` raises `FileNotFoundError` when the file does not exist.

## Load Files From a Directory

```python
from cereja.file import FileIO

files = FileIO.load_files("path/to/dir", recursive=True)

for file in files:
    print(file.path)
```

## Path Helpers

```python
import cereja as cj

path = cj.Path(".")
print(path.exists)
print(path.list_files())
```

`Path` exposes common file and directory operations such as joining paths, listing files, moving files, removing files,
and reading metadata. `Path.list_dir(include_hidden=True)` includes dotfiles;
`raise_errors=True` propagates permission errors instead of returning an empty
list.

Render a repository tree from Python or use the equivalent CLI command:

```python
import cereja as cj

print(cj.render_repository_tree(".", depth=2))
```

The renderer applies common `.gitignore` rules and excludes common caches while
keeping the implementation dependency-free.

## Supported File Formats

`FileIO` has specialized parsing support for common formats including:

- `.txt`
- `.json`
- `.csv`
- `.zip`
- `.vtt`
- `.srt`
