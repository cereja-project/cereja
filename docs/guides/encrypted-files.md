# Authenticated range files

Install the optional provider with `python -m pip install "cereja[crypto]==2.8.0"`.
The base distribution has no required runtime packages. Importing this module does
not import PyNaCl or install software. Existing CJZ archives and the historical
`encrypt_file` format keep their [original readers](compression-and-encryption.md).
There is no automatic migration or fallback.

## Write and serve ranges

```python
from cereja.hashtools import encrypted_files as ef

key = ef.new_key()  # Store securely or wrap before writing.
identity = ef.Context(b"asset-17", b"revision-1", b"video", b"video/mp4")
with ef.writer("asset.cjf", key, identity, expected_size=6) as out:
    out.write(b"ab")
    out.write(b"cdef")
    out.finalize()
with ef.reader("asset.cjf", key, identity) as source:
    assert source.size == 6
    assert source.read(4, 8) == b"ef"
    assert source.read(0, 2) == b"ab"
    source.verify()
```

The same module is available as `cereja.encrypted_files`. Use a random 32-byte
key, never password bytes as a file key. `Context(object_id, revision, purpose,
metadata=b"")` requires nonempty bytes for the first three fields. Supply all
four from a trusted source on every open. Canonicalize structured metadata
yourself. They are authenticated externally and cannot be recovered from the file.
Use different purposes (for example `b"index"`, `b"snapshot"` and `b"video"`)
and unique revisions. Use separate keys for independent access or recovery.
For small binary values use `ef.seal(data, key, identity)` and
`ef.unseal(record, key, identity)`. Both materialize the complete record.

* `writer(path, key, context, *, expected_size=None, overwrite=False)` accepts
  variable-sized bytes through `write(data)`, returning their count. Supply
  expected size to detect an upstream short or long stream. Without it, the caller
  decides when input is complete. `finalize()` requests publication on successful
  exit. Call `cancel()` to discard. Leaving without either raises `IncompleteError`.
  Propagate upstream failures. A caught write failure still prevents finalization.
* Only ciphertext and an initially blank header go to a temporary sibling. The
  final header, flush, file fsync and close precede exclusive hard-link publication
  or explicit atomic replacement. Existing links and non-regular targets are
  refused. Use a private, trusted directory and distinct destinations. A byte
  stream cannot identify its source path. The caller must exclude source aliases.
  Before publication, errors preserve the previous version. Interruption after
  link or replacement cannot roll it back. A crash or cleanup failure may leave
  an encrypted sibling. No directory fsync or power-loss durability is promised.
* `reader(path, key, context)` authenticates the header and checks physical length
  at open. Use a stable, immutable regular file throughout the session and one
  owner per reader or writer. Do not share across threads or fork a live writer.
  `size` does not scan the payload. `read(offset, length)` collects the requested
  result. `iter_range(offset, length)` bounds memory to a few blocks independent of
  file size. Both clip at EOF. Zero length and offsets at or past EOF give empty
  results. Negative values, booleans and non-integers raise `ValueError` (on
  iteration for the iterator).
* Each touched block authenticates before release. Earlier verified slices may
  have been consumed if a later block fails. A successful range says nothing
  about skipped blocks. `verify()` checks every block against the opened header.
  Neither validates freshness. Keep a trusted current revision outside storage
  to detect replay. Length is inferable from physical size.

All operational errors below derive from `cereja.CryptoError`. Catch subclasses
first. `CredentialError` covers wrong keys, passwords, context and damaged
authentication data that cannot reliably be distinguished. It and
`IncompleteError` (unfinished or short input) subclass `IntegrityError`, which
also covers block failures and extra bytes. `FormatError` indicates an unknown
format, `ProviderError` a missing or failed provider and `StorageError` a refused
destination or storage failure. Check publication state before retrying.
Callers must protect keys and raw bytes, avoid logging exception locals, and
avoid passing secrets on command lines. Python cannot guarantee memory erasure.

## Passwords and recovery

```python
from cereja import atomic_write

vault = ef.Context(b"vault-7", b"1", b"master-key")
envelope = ef.wrap_key(key, password, vault)
atomic_write("vault.key", envelope, overwrite=False)
recovered = ef.unwrap_key(envelope, password, vault)
replacement = ef.change_password(envelope, password, new_password, vault)
atomic_write("vault.key", replacement, overwrite=True)
```

Supply nonempty byte passwords from a secure prompt or secret store. Choose a
consistent encoding, e.g. UTF-8, and strong unique passwords. Each operation
uses a fresh random salt when wrapping. Unwrap once per session when appropriate.
Limit concurrent derivations and attempts. An attacker with an envelope can try
passwords offline. Back up the envelope, identities and payload consistently.
Losing the password and all independent key backups loses access. Old envelopes
and passwords still open the same master key. To revoke a compromised key or
old backup, rotate the key and re-encrypt data with fresh revisions.
The executable [synthetic video example](https://github.com/cereja-project/cereja/blob/develop/examples/encrypted_video.py)
writes YUV4MPEG2 frames, reads the tail and start, rotates the password and
compares SHA-256 digests of the complete ciphertext.

## Version 1 wire format

All integers are unsigned big-endian. AEAD is libsodium combined
[XChaCha20-Poly1305](https://doc.libsodium.org/secret-key_cryptography/aead/chacha20-poly1305/xchacha20-poly1305_construction)
with a 16-byte tag. AAD is the eight ASCII format bytes followed by SHA-256 of
the four context fields in order, each prefixed by its 8-byte length. Each file
uses a fresh random 16-byte nonce prefix. Never reuse a prefix with the same key.

| Format | Bytes in order |
| --- | --- |
| File | `CJFILE01`, prefix, AEAD of 8-byte logical size using nonce prefix + uint64(0), then sealed blocks |
| Block i (zero based) | AEAD of up to 262144 bytes using nonce prefix + uint64(i+1), same file AAD |
| Record | `CJRECD01`, random 24-byte nonce, AEAD of the entire value |
| Envelope | `CJWRAP01`, 16-byte salt, random 24-byte nonce, AEAD of the 32-byte key with salt appended to envelope AAD |

The envelope version fixes [Argon2id](https://pynacl.readthedocs.io/en/latest/password_hashing/)
v1.3, 32 output bytes, opslimit 3, memlimit 67108864 bytes (libsodium, one lane).
The 96-byte envelope accepts no caller-controlled cost parameters. Changing the
profile requires a new version. File size is limited to 2^60 minus one bytes.
Empty files have only the 48-byte header. Only the last block may be short.
Block i starts at 48 + i × 262160. Exact length must equal 48 + logical size +
16 × ceil(logical size / 262144). The committed header binds completion and
length, the nonce binds order, and verification checks the exact expected record
length. This framing has code review and compatibility tests, not a formal audit.

## Multiple files

`encrypt_files(paths, password, output_path, *, overwrite=False)` streams a
DEFLATE ZIP of up to 1024 ordinary files into a single encrypted bundle. Names
are basenames only. Portable name collisions are refused. Keep inputs stable.
Avoid compressing secrets alongside attacker-controlled data when compressed
length could reveal information. `decrypt_files(path, password, output_path, *,
overwrite=False)` verifies the bundle and atomically writes a **plaintext ZIP**
at the requested destination. Use a protected directory, including during
staging. Neither function extracts members. Both return the output path.

The standalone CLI bundle stores `CJZIP001`, the 96-byte envelope and the range
file above. Its contexts use object ID `CJZIP001`, revision `1`, purposes
`master-key` and `zip` respectively, and empty metadata (all bytes). Its
identity is self-contained, so it cannot detect substitution of another whole
bundle with the same password. For external identity and independent envelope
rotation use the separate file and envelope APIs. See [CLI usage](../cli.md).

## Provider decision and measurements

[PyNaCl 1.6.2](https://pypi.org/project/PyNaCl/1.6.2/#files) (Apache-2.0,
libsodium ISC) and [cryptography 51.0.1](https://pypi.org/project/cryptography/51.0.1/#files)
(Apache-2.0 or BSD-3-Clause) are maintained PyCA bindings. Their stable ABI
wheels cover standard CPython 3.11 through 3.14 on x86-64 Windows and Linux
and Apple Silicon macOS. PyNaCl also offers a universal2 macOS wheel.
Check wheel tags for other platforms. AES-GCM via cryptography was faster here,
but needs a different nonce and file-key allocation scheme. PyNaCl combines
long nonces, independent AEAD records and Argon2id in a single optional provider.
Sequential secretstream alone requires prior state for a seek.

Measured on Windows 11 x64, CPython 3.14.5, PyNaCl 1.6.2. One process per
size. Counts are successful stream bytes including the header rewrite, excluding
filesystem metadata. Cold means first read with a fresh reader including open.
OS caches were left enabled after writing. These are application I/O counts and
latencies, not physical disk traffic or uncached device timings.

| MiB | Peak MiB before / after KDF | Write / verify MiB/s | Written / read bytes | Open ms | Cold / repeated tail ms | KDF ms |
| --- | --- | --- | --- | --- | --- | --- |
| 8 | 25.72 / 89.57 | 138 / 636 | 8389216 / 8389168 | 0.053 | 0.662 / 0.433 | 54.3 |
| 256 | 25.56 / 90.07 | 268 / 826 | 268451936 / 268451888 | 0.066 | 0.730 / 0.436 | 55.6 |
| 2048 | 25.67 / 90.21 | 366 / 814 | 2147614816 / 2147614768 | 0.061 | 0.767 / 0.261 | 65.5 |

Every 4096-byte tail read fetched 262208 bytes including open or 262160 on
the existing handle. In the 2048 MiB run a raw block read took 0.008 ms,
PyNaCl encryption 0.270 ms and AES-GCM 0.030 ms. These primitive measurements
include nonce generation and exclude storage. Timings vary with hardware.

### Reproduce

Run `python -S -m unittest tests.testcrypto tests.test_crypto_safety -v` from the
checkout. With the extra installed, set `CEREJA_LARGE_TEST=1` and run
`python -m unittest tests.test_encrypted_files tests.test_zip_cli -v` with at
least 3 GiB free. For the following standalone measurement only, install
`PyNaCl==1.6.2 cryptography==51.0.1 psutil==7.2.2` alongside Cereja 2.8.0.
Save the snippet locally as `measure.py` and run `python measure.py 8`, then
repeat with 256 and 2048. It instruments private helpers in that process only.
Repeated timings use the median of 21 samples (five for Argon2id).

```python
import os, sys, tempfile
from pathlib import Path
from statistics import median
from time import perf_counter as now
from cereja import encrypted_files as ef
from nacl.bindings import crypto_aead_xchacha20poly1305_ietf_encrypt as encrypt

mib = int(sys.argv[1])
size = mib << 20
key, block = ef.new_key(), os.urandom(ef.BLOCK_SIZE)
ctx = ef.Context(b"synthetic", b"1", b"video")
counts = [0, 0]
read, store = ef._read, ef._store

def counted_read(stream, n):
    result = read(stream, n)
    counts[0] += len(result)
    return result

def counted_store(stream, data):
    store(stream, data)
    counts[1] += len(data)

def measure(fn, n=21):
    samples = []
    for _ in range(n):
        start = now()
        fn()
        samples.append((now() - start) * 1000)
    return round(median(samples), 4)

ef._read, ef._store = counted_read, counted_store
with tempfile.TemporaryDirectory() as folder:
    path = Path(folder) / "file"
    start = now()
    with ef.writer(path, key, ctx, expected_size=size) as sink:
        for _ in range(size // len(block)):
            sink.write(block)
        sink.finalize()
    print("write MiB/s, bytes", round(mib / (now() - start), 2), counts[1])
    def cold():
        with ef.reader(path, key, ctx) as src:
            assert src.read(size - 4096, 4096) == block[-4096:]
    def opening():
        with ef.reader(path, key, ctx) as src:
            assert src.size == size
    print("cold ms, bytes", measure(cold, 1), counts[0])
    print("open ms", measure(opening))
    with ef.reader(path, key, ctx) as src:
        counts[0] = 0
        print("repeat ms, bytes", measure(lambda: src.read(size - 4096, 4096)), counts[0] // 21)
    counts[0] = 0
    start = now()
    with ef.reader(path, key, ctx) as src:
        src.verify()
    print("read MiB/s, bytes", round(mib / (now() - start), 2), counts[0])
    with path.open("rb", buffering=0) as f:
        def raw():
            f.seek(-len(block) - 16, 2)
            return f.read(len(block) + 16)
        print("raw read ms", measure(raw))
if os.name == "nt":
    import psutil
    def peak():
        return psutil.Process().memory_info().peak_wset
else:
    import resource
    def peak():
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == "darwin" else 1024)
print("peak MiB", round(peak() / 2**20, 2))
print("PyNaCl ms", measure(lambda: encrypt(block, bytes(40), os.urandom(24), key)))
password = os.urandom(32)
print("Argon2id ms", measure(lambda: ef._derive(password, os.urandom(16)), 5))
print("peak including KDF MiB", round(peak() / 2**20, 2))
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
aes = AESGCM(ef.new_key())
print("AESGCM ms", measure(lambda: aes.encrypt(os.urandom(12), block, bytes(40))))
```
