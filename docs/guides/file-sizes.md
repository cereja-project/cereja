# Find large files without reading content

Use the `large-files` command or the Python API to rank regular files by logical size. The scan does not read file contents or require a persistent index.

```python
from cereja.system.file_sizes import find_large_files

report = find_large_files("path/to/data", min_size_bytes=1048576, max_results=20)
for file in report.files:
    print(file.size_bytes, repr(file.path))
print(report.complete, report.reasons, report.results_truncated)
```

```bash
cereja large-files path/to/data --min-size-bytes 1048576 --max-results 20
python -m cereja large-files path/to/data --format json
```

The root is required. Relative roots are made lexically absolute. Hidden files,
binary files, `.git`, caches, compiled files and `.gitignore` itself are eligible.
No file content is opened or read, including ignore files. Enumeration uses
`os.scandir`; sizes and kinds come from metadata with `follow_symlinks=False`.
Only regular files are ranked. Symbolic links, broken links, Windows reparse
points (including junctions), FIFOs, devices and sockets are excluded.
Roots with a linked/reparse component are rejected.

`size_bytes` is the observed logical size (`st_size`), not allocated disk usage.
Sparse/compressed files may occupy different physical space. Hard links count
once per path; there is no inode deduplication or directory-size aggregation.
Results sort by descending size and then case-sensitive relative path, with
`/` separators. API paths are literal data. The CLI uses ASCII JSON escaping for
paths in both text and JSON output, including operational error messages.

## Limits and report

`find_large_files(root, *, min_size_bytes=0, max_results=20,
max_entries=1000000, max_depth=64, max_errors=32)` returns a frozen
`FileSizeReport` containing frozen `FileSize` and `FileSizeError` records.
Integers must meet the documented minima; Boolean values are rejected.

| Argument | Meaning |
| --- | --- |
| `min_size_bytes` | Inclusive minimum logical size, at least zero. |
| `max_results` | Maximum retained file records, at least one. |
| `max_entries` | Maximum entries examined across the scan, at least one. Directories, links, special files and failing entries consume this budget too. |
| `max_depth` | Maximum directory descent below root, at least zero. Zero still examines root files but skips child directories. |
| `max_errors` | Maximum retained error details, at least zero. All errors are counted even after this cap. |

| Report field | Meaning |
| --- | --- |
| `root`, `files` | Absolute root and retained `(path, relative_path, size_bytes)` records. |
| `complete`, `reasons` | Whether traversal finished within the chosen scope without errors or skipped directories. Reasons are `max_entries`, `max_depth`, or `filesystem_error`. Excluded links/special files do not make a scan incomplete. |
| `results_truncated` | More qualifying regular files were observed than retained. This can be true for a complete scan. |
| `examined_entries` | Entries obtained from directory iterators, including metadata failures. |
| `scanned_files`, `matched_files` | Successfully identified regular files, and those meeting the threshold. |
| `skipped_links`, `skipped_special` | Excluded link/reparse entries and other non-regular entries. |
| `error_count`, `errors`, `errors_truncated` | Total failures, bounded `(path, operation, errno)` details, and whether details were omitted. |

A limit on retained results does not shorten traversal. A complete scan ranks
all eligible files observed within the root. An incomplete scan ranks only the
examined portion and cannot establish the largest files in the whole root.
Enumeration order is OS-dependent; partial rankings can differ across scans.
At an exact entry cap, the report conservatively remains incomplete because
it does not read an additional entry to determine EOF. Omitted counts are unknown.

Invalid/missing roots and failures while validating root components raise an
`OSError` subclass. Later metadata/enumeration failures preserve prior results,
increment the error count and make the report incomplete. Failure to enumerate
an otherwise valid root also produces an incomplete report. Invalid limits
raise `ValueError`.

CLI flags have the same names with hyphens. `--format text` is the default;
`--format json` serializes every report field. Exit codes are 0 for a complete
scan (even with truncated results), 1 for root validation failure, 2 for usage
errors and 3 for an incomplete scan, including enumeration errors. No matching
files is a valid complete result.

## Resource and filesystem boundary

The scanner maintains a bounded top-k heap rather than retaining the entire
inventory. It retains at most `max_results` candidates, `max_errors` error
details and one directory iterator per active level (at most `max_depth + 1`).
All iterators close on normal completion, limits, errors and interruption.
Storage also includes path strings and the active directory stack. These
logical bounds do not establish a process RSS limit. Metadata traversal is
linear in entries, with heap work up to `O(N log K)` and an additional
`O(K log K)` final sort. Ancestor revalidation adds metadata work per descent.

Directory components are checked again before descent. Use owned, trusted
trees: separate metadata checks and enumeration cannot prevent hostile
concurrent ancestor replacement between OS calls. Ordinary links/reparse
points are excluded, but there is no race-proof containment guarantee.
Metadata may change during or after a scan; the result is not an atomic
filesystem snapshot. OS calls can block, including on network filesystems.
Entry/depth limits provide no wall-clock deadline or cancellation guarantee.
