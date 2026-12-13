"""Read-only PQMEM1 reader. No extraction, persistent index, network or model dependency."""
import argparse
from compression import zstd
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import struct
import unicodedata
import zipfile

CHUNK = 65536
MAX_FILE = 2 * 1024**2
MAX_TOTAL = 64 * 1024**2
BLOCK = struct.Struct("<8sBII32s")
HASH = re.compile("[0-9a-f]{64}")
RESERVED = {"AUX", "PRN", "CON", "NUL", "CONIN$", "CONOUT$"} | {
    prefix + digit for prefix in ("COM", "LPT") for digit in "0123456789¹²³"
}


def require(value, message="Nieprawidłowa paczka PQMEM1."):
    if not value:
        raise ValueError(message)


def object_name(digest):
    require(isinstance(digest, str) and HASH.fullmatch(digest))
    return f"objects/{digest[:2]}/{digest}.pqb"


def path_key(path):
    require(isinstance(path, str) and len(path.encode()) <= 4096)
    parts = path.split("/")
    require(len(parts) >= 2 and parts[0] in ("knowledge", "memory"))
    require(path.lower().endswith((".txt", ".md")))
    for part in parts:
        require(part and len(part.encode()) <= 255 and not part.endswith((".", " ")))
        require(not any(ord(c) < 32 or ord(c) == 127 or c in '<>:"\\|?*' for c in part))
        require(part.split(".")[0].rstrip().upper() not in RESERVED)
    return unicodedata.normalize("NFC", path.lower())


def unique_keys(pairs):
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


def decode(block, digest, expected):
    require(BLOCK.size < len(block) <= BLOCK.size + expected)
    magic, codec, size, stored, checksum = BLOCK.unpack_from(block)
    require(magic == b"PQPFS001" and size == expected and checksum.hex() == digest)
    payload = block[BLOCK.size:]
    require(codec in (0, 1) and len(payload) == stored)
    if codec:
        dec = zstd.ZstdDecompressor(options={zstd.DecompressionParameter.window_log_max: 20})
        payload = dec.decompress(payload, max_length=expected + 1)
        require(dec.eof and not dec.unused_data)
    require(len(payload) == size and sha256(payload).hexdigest() == digest, "Niezgodny SHA-256 bloku.")
    return payload


def passages(data):
    start = 0
    while start < len(data):
        end = min(start + 1536, len(data))
        if end < len(data):
            split = data.rfind(b"\n", start + 768, end)
            if split < 0:
                split = data.rfind(b" ", start + 768, end)
            if split >= 0:
                end = split + 1
            while data[end] & 0xC0 == 0x80:
                end -= 1
        yield start, end, data[start:end].decode("utf-8")
        start = end


class Snapshot:
    def __init__(self, path, *, expected_manifest=None):
        self.stream = Path(path).open("rb")
        self.zip = self.db = None
        self.blocks_read = 0
        try:
            # PQMEM1 is a bounded, single-disk ZIP without a comment or ZIP64.
            size = self.stream.seek(0, 2)
            require(22 <= size <= 68 * 1024**2)
            self.stream.seek(-22, 2)
            magic, disk, first, n, total, length, offset, comment = struct.unpack(
                "<4s4H2IH", self.stream.read(22))
            require(magic == b"PK\x05\x06" and disk == first == comment == 0)
            require(1 < n == total <= 1281 and length <= 512 * 1024 and offset + length == size - 22)
            self.zip = zipfile.ZipFile(self.stream)
            names = set()
            for item in self.zip.infolist():
                require(item.filename == item.orig_filename and item.filename not in names)
                require(not item.flag_bits & 1 and item.compress_type == zipfile.ZIP_STORED)
                require(item.file_size == item.compress_size and 0 < item.file_size <=
                        (512 * 1024 if item.filename == "poloqp.json" else BLOCK.size + CHUNK))
                names.add(item.filename)
            require(len(names) == n and "poloqp.json" in names)
            raw = self.zip.read("poloqp.json")
            self.manifest_hash = sha256(raw).hexdigest()
            require(expected_manifest is None or expected_manifest == self.manifest_hash,
                    "Manifest różni się od zatwierdzonego.")
            manifest = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_keys)
            require(isinstance(manifest, dict) and set(manifest) == {"format", "block_bytes", "files"})
            require(manifest["format"] == "PQMEM1" and type(manifest["block_bytes"]) is int
                    and manifest["block_bytes"] == CHUNK)
            require(isinstance(manifest["files"], list) and 1 <= len(manifest["files"]) <= 256)
            self.files = {}
            self.total = 0
            expected = {"poloqp.json"}
            for file in manifest["files"]:
                require(isinstance(file, dict) and set(file) == {"path", "size", "sha256", "blocks"})
                key = path_key(file["path"])
                require(key not in self.files and type(file["size"]) is int and 0 < file["size"] <= MAX_FILE)
                require(isinstance(file["sha256"], str) and HASH.fullmatch(file["sha256"]))
                require(isinstance(file["blocks"], list) and
                        len(file["blocks"]) == (file["size"] + CHUNK - 1) // CHUNK)
                self.total += file["size"]
                require(self.total <= MAX_TOTAL)
                expected.update(object_name(d) for d in file["blocks"])
                self.files[key] = file
            require(names == expected)
            self.unique = len(expected) - 1
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.db is not None:
            self.db.close()
        if self.zip is not None:
            self.zip.close()
        self.stream.close()

    def read(self, path, offset=0, length=CHUNK):
        file = self.files[path_key(path)]
        require(type(offset) is int and 0 <= offset <= file["size"] and
                type(length) is int and 0 <= length <= MAX_FILE)
        end = min(offset + length, file["size"])
        result = bytearray()
        if end == offset:
            return bytes(result)
        for i in range(offset // CHUNK, (end - 1) // CHUNK + 1):
            digest = file["blocks"][i]
            start = i * CHUNK
            chunk = decode(self.zip.read(object_name(digest)), digest, min(CHUNK, file["size"] - start))
            self.blocks_read += 1
            result.extend(chunk[max(0, offset - start):end - start])
        require(len(result) == end - offset)
        if offset == 0 and end == file["size"]:
            require(sha256(result).hexdigest() == file["sha256"], "Niezgodny SHA-256 dokumentu.")
        return bytes(result)

    def index(self):
        """One validation pass, one document at a time. Never execute SQL from the archive."""
        if self.db is not None:
            return
        db = sqlite3.connect(":memory:")
        try:
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("CREATE VIRTUAL TABLE words USING fts5(body, content='', tokenize='unicode61 remove_diacritics 2')")
            db.execute("CREATE TABLE spans(id INTEGER PRIMARY KEY, path TEXT, start INTEGER, end INTEGER)")
            for file in self.files.values():
                path = file["path"]
                data = self.read(path, 0, file["size"])
                require(b"\x00" not in data)
                for start, end, text in passages(data):
                    row = db.execute("INSERT INTO spans(path,start,end) VALUES(?,?,?)",
                                     (path, start, end)).lastrowid
                    db.execute("INSERT INTO words(rowid,body) VALUES(?,?)", (row, text))
            db.commit()
            self.db = db
        except BaseException:
            db.close()
            raise

    def context(self, query, *, budget_bytes=4096, limit=4, prefixes=("knowledge", "memory")):
        require(type(query) is str and 0 < len(query) <= 2000)
        require(type(budget_bytes) is int and 0 < budget_bytes <= CHUNK and type(limit) is int and 1 <= limit <= 50)
        self.index()
        terms = list(dict.fromkeys(t.casefold() for t in re.findall(r"[^\W_]+", query)
                                   if 2 <= len(t) <= 64))[:16]
        result = {"query": query, "budget_bytes": budget_bytes, "content_bytes": 0, "blocks_read": 0, "items": []}
        if not terms:
            return result
        match = " OR ".join(f'"{term}"' for term in terms)
        before = self.blocks_read
        for path, start, end in self.db.execute(
                "SELECT path,start,end FROM words JOIN spans ON spans.id=words.rowid "
                "WHERE words MATCH ? ORDER BY rank,spans.id", (match,)):
            key = path_key(path)
            if not any(not p or key == p or key.startswith(p + "/") for p in prefixes):
                continue
            size = min(end - start, budget_bytes - result["content_bytes"])
            data = self.read(path, start, size)
            # At a partial boundary the final Unicode character may be incomplete.
            while data and start + len(data) < end:
                try:
                    data.decode()
                    break
                except UnicodeDecodeError as exc:
                    require(exc.reason == "unexpected end of data")
                    data = data[:exc.start]
            if not data:
                continue
            result["items"].append({"path": path, "sha256": self.files[key]["sha256"], "byte_start": start,
                                    "byte_end": start + len(data), "text": data.decode()})
            result["content_bytes"] += len(data)
            if result["content_bytes"] == budget_bytes or len(result["items"]) == limit:
                break
        result["blocks_read"] = self.blocks_read - before
        return result


def main():
    parser = argparse.ArgumentParser(description="Sprawdź paczkę PoloqP i wyszukaj fragmenty lokalnie.")
    parser.add_argument("archive")
    parser.add_argument("--query")
    parser.add_argument("--manifest-sha256")
    parser.add_argument("--bytes", type=int, default=4096)
    args = parser.parse_args()
    with closing(Snapshot(args.archive, expected_manifest=args.manifest_sha256)) as snapshot:
        snapshot.index()
        print(json.dumps({"manifest_sha256": snapshot.manifest_hash, "documents": len(snapshot.files),
                          "bytes": snapshot.total, "unique_blocks": snapshot.unique,
                          "index_blocks_read": snapshot.blocks_read}))
        if args.query:
            print(json.dumps(snapshot.context(args.query, budget_bytes=args.bytes), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
