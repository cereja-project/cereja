# Cereja

[![CI](https://github.com/cereja-project/cereja/actions/workflows/pythonpackage.yml/badge.svg)](https://github.com/cereja-project/cereja/actions/workflows/pythonpackage.yml)
[![PyPI](https://img.shields.io/pypi/v/cereja)](https://pypi.org/project/cereja/)
[![Documentation](https://readthedocs.org/projects/cereja/badge/?version=latest)](https://cereja.readthedocs.io/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Cereja is a collection of Python utilities for working with files, making HTTP requests, and automating local tasks. Use it as a library or from the command line. It requires Python 3.11 or newer and has no runtime dependencies.

## Install

```sh
python -m pip install cereja
```

## First steps

Write and reload a JSON file using the same API:

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from cereja.file import FileIO

with TemporaryDirectory() as directory:
    path = Path(directory) / "report.json"
    FileIO.create(path, {"status": "ready"}).save()
    assert FileIO.load(path).data == {"status": "ready"}
```

Inspect your current directory from the terminal:

```sh
cereja tree . --depth 2
cereja large-files . --min-size-bytes 1048576 --max-results 10
```

`tree` respects common `.gitignore` rules. `large-files` ranks regular files by size without reading their contents and does not apply repository ignore rules.

## Documentation

- [Start here](https://cereja.readthedocs.io/en/latest/getting-started.html): install Cereja and run your first examples.
- [HTTP and downloads](https://cereja.readthedocs.io/en/latest/guides/http.html): make requests, stream responses, and download files.
- [Command-line reference](https://cereja.readthedocs.io/en/latest/cli.html): find commands for files, archives, and system information.
- [Python API reference](https://cereja.readthedocs.io/en/latest/api/index.html): look up modules, classes, and functions.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for development and testing, or [open an issue](https://github.com/cereja-project/cereja/issues/new/choose) to report a problem.

Cereja is distributed under the [MIT License](LICENSE). For academic use, see [CITATION.cff](CITATION.cff).
