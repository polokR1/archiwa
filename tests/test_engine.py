import argparse
from contextlib import closing
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "memory"))
from pqmem import CHUNK, Snapshot, object_name
from localdev import export_approved, local_tools

ENGINE = ROOT / "build" / "verify-engine.exe"
AI_FS = None


class Tests(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory(dir=ROOT / "build")
        self.addCleanup(area.cleanup)
        self.root = Path(area.name)
        self.path = self.root / "próba.pqmem"
        self.text = self.root / "łódź.txt"
        self.text.write_bytes(b"A" * CHUNK + b"B" * CHUNK + b"\nZefir 19471\n")
        self.other = self.root / "nota.md"
        self.other.write_bytes(b"A" * CHUNK + "Żółty samochód".encode())

    def engine(self, *args, fail=False):
        result = subprocess.run([ENGINE, *args], capture_output=True, timeout=30)
        self.assertEqual(result.returncode, int(fail), result.stderr)
        self.assertFalse(list(self.root.glob(".archiwa-*")))

    def pack(self):
        self.engine("pack", self.path, "pqmem", self.text, self.other)

    def test_ranges_dedup_and_search(self):
        self.pack()
        self.engine("test", self.path)
        with closing(Snapshot(self.path)) as snapshot:
            self.assertEqual(snapshot.unique, 4)
            self.assertEqual(snapshot.blocks_read, 0)
            self.assertEqual(snapshot.read("knowledge/łódź.txt", CHUNK - 2, 4), b"AABB")
            self.assertEqual(snapshot.blocks_read, 2)
            snapshot.index()
            hit = snapshot.context("Zefir")
            self.assertEqual(len(hit["items"]), 1)
            self.assertIn("19471", hit["items"][0]["text"])
            self.assertLess(hit["blocks_read"], snapshot.unique)
            self.assertFalse(snapshot.context("Zefir", prefixes=())["items"])
            self.assertEqual(snapshot.context("Zefir", budget_bytes=2)["content_bytes"], 2)
            self.assertLess(self.path.stat().st_size, snapshot.total // 8)
            self.assertEqual(snapshot.read("knowledge/nota.md", CHUNK), "Żółty samochód".encode())
        with self.assertRaises(ValueError):
            Snapshot(self.path, expected_manifest="0"*64)

    def test_mutation(self):
        self.pack()
        with zipfile.ZipFile(self.path) as source:
            original = {key: source.read(key) for key in source.namelist()}
        for variant in ("data", "name", "extra", "length", "hash", "duplicate", "folder"):
            with self.subTest(variant=variant):
                content = original.copy()
                manifest = json.loads(content["poloqp.json"])
                file = manifest["files"][0]
                if variant == "data":
                    key = object_name(file["blocks"][-1])
                    content[key] = content[key][:-1] + b"!"
                elif variant == "name":
                    file["path"] = "knowledge/../foo.txt"
                elif variant == "extra":
                    content["extra"] = b"hidden"
                elif variant == "length":
                    file["size"] += 1
                elif variant == "hash":
                    file["sha256"] = "f"*64
                elif variant == "duplicate":
                    manifest["files"].append(file)
                else:
                    file["path"] = "work/secret.txt"
                content["poloqp.json"] = json.dumps(manifest).encode()
                with zipfile.ZipFile(self.path, "w") as archive:
                    for key, value in content.items():
                        archive.writestr(key, value)
                with self.assertRaises(ValueError):
                    with closing(Snapshot(self.path)) as snapshot:
                        snapshot.index()

    def test_reject_bad_inputs_and_no_overwrite(self):
        for name, value in [("bad.txt", b"no\x00"), ("x.md", b"\xff"), ("x.txt", b""),
                            ("big.txt", b"a"*(2*1024**2+1)), ("binary.exe", b"hello")]:
            file = self.root / name
            file.write_bytes(value)
            self.engine("pack", self.path, "pqmem", self.text, file, fail=True)
            self.assertFalse(self.path.exists())
        self.engine("pack", self.path, "pqmem", self.text, self.text, fail=True)
        first, second = self.root / "café.md", self.root / "cafe\u0301.md"
        first.write_bytes(b"first")
        second.write_bytes(b"second")
        self.engine("pack", self.path, "pqmem", first, second, fail=True)
        self.assertFalse(self.path.exists())
        self.path.write_bytes(b"untouched")
        self.engine("pack", self.path, "pqmem", self.text, fail=True)
        self.assertEqual(self.path.read_bytes(), b"untouched")

    def test_utf8_crosses_block_and_budget_boundaries(self):
        body = b" " * (CHUNK - 1) + "Źródło Bursztyn".encode()
        self.text.write_bytes(body)
        self.engine("pack", self.path, "pqmem", self.text)
        with closing(Snapshot(self.path)) as snapshot:
            snapshot.index()
            self.assertEqual(snapshot.context("?")["blocks_read"], 0)
            hit = snapshot.context("Bursztyn")["items"][0]
            self.assertIn("Źródło", hit["text"])
            start = hit["byte_start"]
            budget = CHUNK - start + 3  # cuts the first byte of ó
            result = snapshot.context("Bursztyn", budget_bytes=budget)
            self.assertTrue(result["items"][0]["text"].endswith("Źr"))
            self.assertLessEqual(result["content_bytes"], budget)

    def test_selective_retrieval_16_mib(self):
        # A deliberately repetitive corpus with one distinct marker near the end of each file.
        docs = []
        block = (b"Archiwum. " * CHUNK)[:CHUNK-1] + b"\n"
        for i in range(16):
            doc = self.root / f"note-{i}.md"
            tail = f"\nRejestr{i:03d} wynik {7919+i}\n".encode()
            doc.write_bytes(block * 15 + block[:-len(tail)] + tail)
            docs.append(doc)
        self.engine("pack", self.path, "pqmem", *docs)
        with closing(Snapshot(self.path)) as snapshot:
            snapshot.index()
            self.assertEqual((snapshot.total, snapshot.unique, snapshot.blocks_read), (16 * 1024**2, 17, 256))
            lengths = []
            for i, doc in enumerate(docs):
                hit = snapshot.context(f"Rejestr{i:03d}", budget_bytes=3072)
                item, = hit["items"]
                self.assertEqual(item["path"], "knowledge/" + doc.name)
                self.assertIn(f"wynik {7919+i}", item["text"])
                self.assertEqual(hit["blocks_read"], 1)
                lengths.append(hit["content_bytes"])
            print(f"16 MiB, 16/16 hits, 1 block/query, {max(lengths)} B max excerpt", flush=True)

    def test_formats(self):
        for fmt in ("zip", "7z", "tgz", "aes"):
            with self.subTest(fmt=fmt):
                archive = self.root / ("test." + fmt)
                output = self.root / fmt
                self.engine("pack", archive, fmt, self.text, self.other)
                password = ["test-password"] if fmt == "aes" else []
                if password:
                    self.engine("unpack", archive, output, "bad-password", fail=True)
                    self.assertFalse(output.exists())
                self.engine("test", archive, *password)
                self.engine("unpack", archive, output, *password)
                for source in (self.text, self.other):
                    self.assertEqual((output / source.name).read_bytes(), source.read_bytes())
                if fmt == "zip":
                    with zipfile.ZipFile(archive) as check:
                        self.assertIsNone(check.testzip())
                if fmt == "tgz":
                    with tarfile.open(archive) as check:
                        self.assertEqual(check.extractfile(self.text.name).read(), self.text.read_bytes())

    def test_compressed_tar(self):
        for fmt in ("bz2", "xz", "zst"):
            archive = self.root / ("data.tar." + fmt)
            with tarfile.open(archive, "w:" + fmt) as stream:
                info = tarfile.TarInfo(self.text.name)
                info.size = self.text.stat().st_size
                stream.addfile(info, io.BytesIO(self.text.read_bytes()))
            output = self.root / fmt
            self.engine("unpack", archive, output)
            self.assertEqual((output / self.text.name).read_bytes(), self.text.read_bytes())

    def test_refuse_unsafe_paths(self):
        for name in ("../outside.txt", "NUL.txt", "folder/../../outside.txt", "C:/outside.txt"):
            archive = self.root / "unsafe.zip"
            with zipfile.ZipFile(archive, "w") as data:
                data.writestr("first", b"partial")
                data.writestr(name, b"denied")
            self.engine("unpack", archive, self.root / "target", fail=True)
            self.assertFalse((self.root / "target").exists())
            self.assertFalse((self.root / "outside.txt").exists())

    def test_ai_fs(self):
        if not AI_FS:
            self.skipTest("Use --ai-fs with trusted experiment source to run the cross-project test")
        from poloqpfs import Change, Volume
        volume, key = Volume.create(self.root / "volume")
        self.addCleanup(volume.close)
        path = "knowledge/łódź.txt"
        proposal = volume.propose([Change.put(path, self.text.read_bytes(), index_text=True)],
                                  actor="test", reason="PQMEM")
        with self.assertRaises(FileNotFoundError):
            export_approved(volume, [path], self.path)
        self.assertFalse(self.path.exists())
        volume.approve(proposal, owner_key=key, approver="test")
        volume.propose([Change.put(path, b"pending")], actor="test", reason="unapproved")
        digest = export_approved(volume, [path], self.path)
        self.engine("test", self.path)
        with closing(Snapshot(self.path, expected_manifest=digest)) as snap:
            self.assertEqual(snap.read(path, 0, 3 * CHUNK), self.text.read_bytes())
            self.assertFalse(local_tools(snap, ["memory"]).call("fs_context", {"query": "Zefir"})["items"])
            with self.assertRaises(ValueError):
                local_tools(snap, ["knowledge"]).call("fs_propose", {})
        other = self.root / "from-engine.pqmem"
        self.engine("pack", other, "pqmem", self.text)
        with closing(Snapshot(other)) as snap:
            result = local_tools(snap, ["knowledge"]).call("fs_context", {"query": "Zefir"})
            self.assertIn("19471", result["items"][0]["text"])
            self.assertEqual(snap.files[path]["blocks"], [o["sha256"] for o in volume.manifest(path)["objects"]])
            with zipfile.ZipFile(other) as zip_in:
                for index, digest in enumerate(snap.files[path]["blocks"]):
                    obj = volume._object_path(digest)
                    obj.write_bytes(zip_in.read(object_name(digest)))
                    decoded, _, _ = volume._decode_object(digest)
                    self.assertEqual(decoded, self.text.read_bytes()[index*CHUNK:(index+1)*CHUNK])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--ai-fs", type=Path)
    args = parser.parse_args()
    AI_FS = args.ai_fs
    if AI_FS:
        sys.path.insert(0, str(AI_FS.resolve(strict=True)))
    unittest.main(argv=[sys.argv[0]], verbosity=2)
