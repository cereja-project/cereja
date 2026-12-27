# Changelog

## 2.9.0

* Added `cereja.mltools.preprocess.convert_number_to_spelled`, which writes the
  numbers of a text in full in Brazilian Portuguese: whole numbers, decimals,
  money, percentages, times, dates, ordinals, ranges and codes. Text inside
  square brackets is not changed.
* Fixed `convert_spelled_to_number` for thousands and larger scales:
  "dois mil trezentos e quarenta e cinco" now gives 2345 instead of 1347. It
  also reads "quatorze", feminine numbers such as "duas" and "duzentas", and
  plurals such as "milhões". As a result, "duas casas" now becomes "2 casas".

## 2.8.0

* Added authenticated range files, incremental binary writes, protected records
  and password envelopes through the optional `crypto` extra (#362).
* Added encrypted ZIP bundles for multiple input files and exclusive extraction
  of ordinary stored and DEFLATE ZIP archives with `cereja decompress`.
* Improved context snippets to include every query term within bounds (#361).
* Updated contributor instructions for stateful I/O and reuse (#365).
* Made module re-exports explicit in generated typing declarations.
  The base installation and historical encryption formats remain unchanged.
