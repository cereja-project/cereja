# Command-line reference

Run `cereja --help` to see the complete command list or `cereja <command> --help` to look up flags. The commands also work as `python -m cereja <command>`.

## Repository tree

```sh
cereja tree . --depth 2
```

Shows directories before files, respects common `.gitignore` rules, and does not traverse symbolic links. See [repository traversal](guides/repository-traversal.md) for filtering behavior.

## Large files

```sh
cereja large-files . --min-size-bytes 1048576 --max-results 20 --format json
```

Ranks regular files by logical size without reading content. Unlike `tree`, it does not apply repository ignore rules. Exit code 3 indicates an incomplete scan; exit code 0 means the scan completed, even if more files matched than fit in the returned list. See [scan limits and report fields](guides/file-sizes.md).

## Compress and decompress

```sh
cereja compress path/to/input -o output.cjz
cereja decompress output.cjz -o path/to/destination
```

Use `--quiet` to suppress progress. See [compression and encryption](guides/compression-and-encryption.md) for options and [bounded archives](guides/bounded-archives.md) for the Python extraction API.

### ZIP and encrypted bundles

```sh
cereja decompress archive.zip
cereja encrypt first.txt second.txt -o bundle.zip.enc
cereja decrypt bundle.zip.enc
cereja decompress bundle.zip -o restored
```

Plain ZIP extraction needs no extra. Use a new destination (by default the
archive name without its ZIP suffix). Existing directories are never merged or
replaced, even with `--force`. Use `--archive-type zip` for a different suffix.
Stored and DEFLATE entries are supported. The command refuses encrypted ZIP
members, links, unsafe names and collisions. Limits are 64 MiB input, 256 MiB
per file, 512 MiB total output, 1024 entries, 16 path components and 1024 UTF-8
bytes per name. ZIP metadata is parsed in memory. Exclusive publication requires
Windows rename, Linux renameat2 or macOS renamex_np on a supporting filesystem.

Multi-file encryption requires the [crypto extra](guides/encrypted-files.md).
The default output is the first path plus `.bundle.zip.enc`. Enter passwords at
the prompt. Decrypting removes the outer encryption and writes a normal,
unencrypted ZIP. Larger ZIPs may require another extractor. Single-file
encryption and CJZ compression retain their existing formats.

## Context

```sh
cereja context search --root . --query "FileIO" --extension py
cereja context list --root . --max-results 20
```

Searches UTF-8 files under explicit roots without modifying them. Each result shows up to `--max-snippets` matching lines. When the first matches leave a query term out and other lines can show more of the terms, those lines are chosen instead (best effort); snippets stay in file order. `list` inventories matching paths without returning file content. The [cache guide](guides/context-cache.md) explains opt-in persistence and limits.

## HTTP and downloads

```sh
cereja http https://example.com
cereja download https://example.com -o example.html
```

See [HTTP and downloads](guides/http.md) for request options, errors, streaming, and how downloads handle existing files.

## System information

```sh
cereja system --help
```

See [System information](guides/system-info.md) for supported checks, output formats, and platform limits.

## Windows Explorer menu

```sh
cereja system menu install    # add the Cereja menu for the current user
cereja system menu status     # check that every item is present and points to this Python
cereja system menu uninstall  # remove it
```

The menu adds a **Cereja** submenu to the right-click menu, with Compress, Compress and encrypt and Encrypt for files, and Compress and Compress and encrypt for folders. `.cjz` files also get **Decompress with Cereja**, and `.enc` files **Decrypt with Cereja**. It writes only under `HKEY_CURRENT_USER\Software\Classes`, needs no administrator rights and calls the Python that ran `install`.

`pip install` cannot run code, so run `install` once after installing Cereja, and again if that Python moves. Items never overwrite existing output; when a command fails, its window stays open to show the error. Each item works on one selected item: with several selected, Explorer opens one window per item, and it hides the items when more than 15 are selected. On Windows 11 the entry appears under **Show more options** unless the classic menu is enabled. `status` exits with code 1 when an item is missing or stale. Every action also lists entries left by older hand-made menus without changing them; the machine-wide (`HKLM`) ones need an administrator to remove.
