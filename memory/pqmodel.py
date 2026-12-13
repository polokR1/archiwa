"""PQMODEL1. Indexed, reversible storage for GGUF weights, independent of inference."""
import argparse
from collections import Counter
from compression import zstd
from contextlib import contextmanager, closing
from hashlib import sha256
import json
import os
from pathlib import Path
import struct
import tempfile

MAGIC = b"PQMODEL1"
SIZE = 2 * 1024**2
WIDTHS = (144, 210)
HEADER = struct.Struct("<8sIQ32s32s")
ENTRY = struct.Struct("<BI32s")
MAX_SIZE = 256 * 1024**3


def check(ok, message="Nieprawidłowy plik PQMODEL1."):
    if not ok:
        raise ValueError(message)


def shuffle(data, width):
    return b"".join(data[i::width] for i in range(width))


def unshuffle(data, width):
    raw = bytearray(len(data))
    rows, remainder = divmod(len(data), width)
    pos = 0
    for i in range(width):
        n = rows + int(i < remainder)
        raw[i::width] = data[pos:pos+n]
        pos += n
    return bytes(raw)


def pack(data):
    options = {0: data, 1: zstd.compress(data, level=3)}
    for width in WIDTHS:
        options[width] = zstd.compress(shuffle(data, width), level=3)
    choice = min(options, key=lambda mode: len(options[mode]))
    return choice, options[choice], min(len(data), len(options[1]))


def unpack(mode, payload, expected=SIZE):
    check(mode in (0, 1, *WIDTHS) and 0 < len(payload) <= expected <= SIZE)
    if mode == 0:
        check(len(payload) == expected)
        return payload
    dec = zstd.ZstdDecompressor(options={zstd.DecompressionParameter.window_log_max: 21})
    raw = dec.decompress(payload, max_length=expected+1)
    check(dec.eof and not dec.unused_data and len(raw) == expected)
    return raw if mode == 1 else unshuffle(raw, mode)


@contextmanager
def publish_new(target, suffix):
    path = Path(target).absolute()
    check(path.suffix.lower() == suffix, f"Oczekiwane rozszerzenie {suffix}.")
    if os.path.lexists(path):
        raise FileExistsError(path)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        pending = Path(tmp) / ("data" + suffix)
        yield pending
        if os.name == "nt":
            pending.rename(path)
        else:
            path.hardlink_to(pending)


class Image:
    """A seekable logical byte range. Reading a range checks only the blocks used."""
    def __init__(self, path, *, expected_hash=None):
        self.stream = Path(path).open("rb")
        self.blocks_read = 0
        self.last = (-1, b"")
        try:
            self.disk_size = os.fstat(self.stream.fileno()).st_size
            header = self.stream.read(HEADER.size)
            check(len(header) == HEADER.size)
            magic, chunk, size, digest, index_hash = HEADER.unpack(header)
            check(magic == MAGIC and chunk == SIZE and 4 <= size <= MAX_SIZE)
            self.size, self.digest = size, digest.hex()
            check(expected_hash is None or expected_hash == self.digest, "Niezgodny identyfikator modelu.")
            count = (size + SIZE - 1) // SIZE
            index = self.stream.read(ENTRY.size * count)
            check(len(index) == ENTRY.size * count and sha256(index).digest() == index_hash)
            offset = HEADER.size + len(index)
            self.blocks = []
            for i, (mode, stored, checksum) in enumerate(ENTRY.iter_unpack(index)):
                raw = min(SIZE, size - i * SIZE)
                check(mode in (0, 1, *WIDTHS) and 0 < stored <= raw and (mode or stored == raw))
                self.blocks.append((offset, stored, mode, raw, checksum))
                offset += stored
            check(offset == self.disk_size)
        except BaseException:
            self.close()
            raise

    def close(self):
        self.last = (-1, b"")
        self.stream.close()

    def block(self, i):
        check(type(i) is int and 0 <= i < len(self.blocks))
        if self.last[0] == i:
            return self.last[1]
        offset, stored, mode, raw, checksum = self.blocks[i]
        self.stream.seek(offset)
        payload = self.stream.read(stored)
        check(len(payload) == stored)
        data = unpack(mode, payload, raw)
        check(sha256(data).digest() == checksum, "Niezgodna suma SHA-256 bloku modelu.")
        if not i:
            check(data[:4] == b"GGUF")
        self.blocks_read += 1
        self.last = (i, data)
        return data

    def read(self, offset, length):
        check(type(offset) is int and type(length) is int and 0 <= offset <= self.size
              and 0 <= length <= 64 * 1024**2, "Niepoprawny zakres lub przekroczono limit odczytu 64 MiB.")
        end = min(offset + length, self.size)
        if offset == end:
            return b""
        return b"".join(self.block(i)[max(0, offset - i*SIZE):end - i*SIZE]
                        for i in range(offset // SIZE, (end - 1) // SIZE + 1))

    def verify(self, output=None):
        digest = sha256()
        self.last = (-1, b"")
        for i in range(len(self.blocks)):
            data = self.block(i)
            digest.update(data)
            if output is not None:
                check(output.write(data) == len(data), "Niepełny zapis GGUF.")
        check(digest.hexdigest() == self.digest, "Niezgodny SHA-256 całego GGUF.")
        return self.digest

    def restore(self, target):
        with publish_new(target, ".gguf") as pending:
            with pending.open("xb") as out:
                self.verify(out)
        return Path(target)

    def info(self):
        return {"sha256": self.digest, "source_bytes": self.size, "archive_bytes": self.disk_size,
                "blocks": len(self.blocks), "methods": dict(Counter(b[2] for b in self.blocks)),
                "savings_pct": round((1 - self.disk_size / self.size)*100, 4)}


def create(source, target, *, expected_hash=None):
    with publish_new(target, ".pqmodel") as pending:
        with Path(source).open("rb") as stream, pending.open("xb") as out:
            size = os.fstat(stream.fileno()).st_size
            check(4 <= size <= MAX_SIZE and stream.read(4) == b"GGUF", "Oczekiwano pliku GGUF.")
            stream.seek(0)
            count = (size + SIZE - 1) // SIZE
            out.seek(HEADER.size + count * ENTRY.size)
            index = bytearray()
            digest = sha256()
            for i in range(count):
                data = stream.read(SIZE)
                check(len(data) == min(size - i * SIZE, SIZE), "Zmieniony rozmiar GGUF.")
                digest.update(data)
                mode, payload, _ = pack(data)
                index.extend(ENTRY.pack(mode, len(payload), sha256(data).digest()))
                out.write(payload)
            check(not stream.read(1) and (expected_hash is None or digest.hexdigest() == expected_hash),
                  "Źródło GGUF różni się od oczekiwanego.")
            out.seek(0)
            out.write(HEADER.pack(MAGIC, SIZE, size, digest.digest(), sha256(index).digest()))
            out.write(index)
        with closing(Image(pending, expected_hash=digest.hexdigest())) as image:
            image.verify()
            result = image.info()
    return result


def main():
    parser = argparse.ArgumentParser(description="PoloqP • bezstratne archiwa modeli GGUF")
    parser.add_argument("command", choices=["pack", "verify", "restore", "read"])
    parser.add_argument("input", type=Path)
    parser.add_argument("output", nargs="?", type=Path)
    parser.add_argument("--sha256")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--length", type=int, default=4096)
    args = parser.parse_args()
    if (args.command in ("pack", "restore")) != bool(args.output):
        parser.error("Wyłącznie pack i restore wymagają ścieżki wyjściowej.")
    if args.command == "pack":
        info = create(args.input, args.output, expected_hash=args.sha256)
    else:
        with closing(Image(args.input, expected_hash=args.sha256)) as image:
            info = image.info()
            if args.command == "read":
                data = image.read(args.offset, args.length)
                info.update(range_bytes=len(data), range_sha256=sha256(data).hexdigest(),
                            blocks_read=image.blocks_read)
            elif args.command == "restore":
                image.restore(args.output)
            else:
                image.verify()
    info["fully_verified"] = args.command != "read"
    print(json.dumps(info, indent=2))


if __name__ == "__main__":
    main()
