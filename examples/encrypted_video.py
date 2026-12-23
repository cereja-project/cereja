"""Write a synthetic YUV4MPEG2 video with an installed cereja[crypto]."""

from hashlib import file_digest
from pathlib import Path
from secrets import token_bytes
from tempfile import TemporaryDirectory

from cereja import atomic_write, encrypted_files as ef


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").digest()


def main():
    with TemporaryDirectory() as directory:
        path = Path(directory) / "video.cjf"
        envelope = path.with_suffix(".key")
        identity = ef.Context(b"demo", b"1", b"video", b"video/x-yuv4mpeg")
        vault = ef.Context(b"demo", b"1", b"master-key")
        key = ef.new_key()
        old, new = token_bytes(32), token_bytes(32)  # Synthetic passwords only.
        atomic_write(envelope, ef.wrap_key(key, old, vault), overwrite=False)
        header = b"YUV4MPEG2 W320 H240 F25:1 Ip A1:1 C420jpeg\n"
        with ef.writer(path, key, identity) as output:
            output.write(header)
            for index in range(50):
                frame = b"FRAME\n" + bytes([16 + index * 4]) * (320 * 240) + b"\x80" * (320 * 120)
                output.write(frame)
            output.finalize()

        before = digest(path)
        with ef.reader(path, ef.unwrap_key(envelope.read_bytes(), old, vault), identity) as source:
            assert source.read(source.size - len(frame), len(frame)) == frame
            assert source.read(0, len(header)) == header

        replacement = ef.change_password(envelope.read_bytes(), old, new, vault)
        atomic_write(envelope, replacement, overwrite=True)
        with ef.reader(path, ef.unwrap_key(envelope.read_bytes(), new, vault), identity) as source:
            source.verify()
        assert digest(path) == before
        print("Verified both ranges and unchanged ciphertext after password rotation.")


if __name__ == "__main__":
    main()
