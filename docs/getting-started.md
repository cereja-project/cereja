# Getting started

Use Cereja when a script needs to download an artifact, find the largest files
in a workspace, or read and write common file formats without pulling in
separate packages. The examples below work with the published package, which
has no runtime dependencies.

## Install Cereja

With Python 3.11 or newer:

```sh
python -m pip install cereja
python -m cereja --version
```

## Download a file without leaving a partial result

Use `download()` when the response should go directly to disk. It writes in chunks
and only publishes the destination after a successful transfer. You can set a byte
limit and protect an existing file without writing your own download loop or
temporary-file cleanup.

```python
from cereja.transfers import download

result = download(
    "https://example.com/",
    "example.html",
    timeout=10,
    max_bytes=50 * 1024 * 1024,
    overwrite=False,
)
print(result.path, result.bytes_transferred)
```

Run this in a directory where `example.html` does not exist. Replace the URL and
destination with your own when downloading an artifact. For a terminal script,
use `cereja download https://example.com/ -o example.html`; that command protects
existing files by default but does not set the Python example's byte limit.
See [HTTP and downloads](guides/http.md) for async downloads and HTTP clients.

## Find the largest files without opening them

Run this from a directory you want to inspect:

```sh
python -m cereja large-files . --min-size-bytes 1048576 --max-results 5 --format json
```

The command ranks up to five regular files of at least 1 MiB using filesystem
metadata, not file contents. The JSON report lets a script distinguish a
complete scan from one stopped by a limit or affected by an error. The scan
does not apply `.gitignore`; for a repository overview that respects common
ignore rules, use `python -m cereja tree . --depth 2`.

See [Find large files](guides/file-sizes.md) for the Python API and report fields.

## Read CSV and write JSON through the same API

`FileIO` selects the format from the extension, so a small script can read a CSV
and save a JSON summary without switching between parser APIs. This example
uses temporary files and prints `{'rows': 2}`.

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from cereja.file import FileIO

with TemporaryDirectory() as directory:
    root = Path(directory)
    source = root / "measurements.csv"
    source.write_text("sensor,value\na,12\nb,18\n", encoding="utf-8")

    table = FileIO.load(source, has_col=True)
    report = root / "summary.json"
    FileIO.create(report, {"rows": len(table.data)}).save()
    print(FileIO.load(report).data)
```

`FileIO` loads data into memory. See [Files and paths](guides/files-and-paths.md)
for supported formats and [the command-line reference](cli.md) for more commands.
