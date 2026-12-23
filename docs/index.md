# Cereja documentation

Cereja is a collection of Python utilities for files, HTTP, and local automation. It runs on Python 3.11 or newer with no runtime dependencies.

```sh
python -m pip install cereja
```

Start with [your first file and command](getting-started.md), or go straight to the task you need:

| If you want to… | Read |
| --- | --- |
| Read and write local files | [Files and paths](guides/files-and-paths.md) |
| Find large files without reading them | [Find large files](guides/file-sizes.md) |
| Make a request or download a file | [HTTP and downloads](guides/http.md) |
| Compress or extract an archive | [Compression and encryption](guides/compression-and-encryption.md) |
| Look up a command or Python symbol | [Command line](cli.md) or [API reference](api/index.md) |

```{toctree}
:maxdepth: 1
:caption: Get started

getting-started
```

```{toctree}
:maxdepth: 1
:caption: Guides

guides/files-and-paths
guides/file-sizes
guides/http
guides/compression-and-encryption
guides/encrypted-files
guides/bounded-archives
guides/repository-traversal
guides/context-cache
guides/display-progress
guides/text-and-data
guides/regex
guides/system-info
```

```{toctree}
:maxdepth: 2
:caption: Reference

cli
api/index
guides/imports
```

[Source on GitHub](https://github.com/cereja-project/cereja) · [Report an issue](https://github.com/cereja-project/cereja/issues/new/choose) · [Package on PyPI](https://pypi.org/project/cereja/)
