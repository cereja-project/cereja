# Getting started

In this tutorial, you will install Cereja, round-trip a JSON file, and inspect a directory from the terminal. The Python example writes only to a temporary directory and cleans it up automatically.

## Install Cereja

Use Python 3.11 or newer. In your Python environment, run:

```sh
python -m pip install cereja
python -m cereja --version
```

The second command prints the installed version. If `cereja` is not on your shell's path, you can use `python -m cereja` in its place.

## Write and read a JSON file

Save this as `first_file.py`:

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from cereja.file import FileIO

with TemporaryDirectory() as directory:
    path = Path(directory) / "report.json"
    FileIO.create(path, {"status": "ready"}).save()
    report = FileIO.load(path).data
    print(report["status"])
```

Run `python first_file.py`. It prints `ready`. The file extension tells `FileIO` to use JSON. See [Files and paths](guides/files-and-paths.md) for other formats and ways to work with directories.

## Inspect a directory from the terminal

From that same directory, run:

```sh
python -m cereja tree . --depth 2
python -m cereja large-files . --max-results 5
```

The first command prints a directory tree. The second lists up to five regular files in descending size order, without opening their contents. An empty directory can produce no matches.

## Next steps

- [Find large files](guides/file-sizes.md) and understand incomplete scans.
- [Make HTTP requests or download a file](guides/http.md).
- Look up flags in the [command-line reference](cli.md) or import paths in the [Python API reference](api/index.md).
