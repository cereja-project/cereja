# Changelog

## 2.8.0

* Added authenticated range files, incremental binary writes, protected records
  and password envelopes through the optional `crypto` extra (#362).
* Added encrypted ZIP bundles for multiple input files and exclusive extraction
  of ordinary stored and DEFLATE ZIP archives with `cereja decompress`.
* Improved context snippets to include every query term within bounds (#361).
* Updated contributor instructions for stateful I/O and reuse (#365).
* Made module re-exports explicit in generated typing declarations.
  The base installation and historical encryption formats remain unchanged.
