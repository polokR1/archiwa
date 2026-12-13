from contextlib import closing
from hashlib import sha256
from pathlib import Path
import random
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "memory"))
import pqmodel as pq
from compression import zstd


class ModelArchiveTests(unittest.TestCase):
    def setUp(self):
        area = tempfile.TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.root = Path(area.name)
        self.raw = self.root / "source.gguf"
        self.package = self.root / "próba.pqmodel"
        self.output = self.root / "restored.gguf"

    def test_seek_and_restore(self):
        rng = random.Random(7)
        data = b"GGUF" + rng.randbytes(pq.SIZE-4) + b"Q" * pq.SIZE + b"end"
        self.raw.write_bytes(data)
        expected = sha256(data).hexdigest()
        info = pq.create(self.raw, self.package, expected_hash=expected)
        self.assertEqual(info["sha256"], expected)
        self.assertEqual(info["blocks"], 3)
        with closing(pq.Image(self.package, expected_hash=expected)) as image:
            self.assertEqual(image.blocks_read, 0)
            self.assertEqual(image.read(pq.SIZE-1, 5), data[pq.SIZE-1:pq.SIZE+4])
            self.assertEqual(image.blocks_read, 2)
            self.assertEqual(image.read(pq.SIZE, 5), b"QQQQQ")
            self.assertEqual(image.blocks_read, 2)
            self.assertEqual(image.read(len(data)-2, 8), b"nd")
            self.assertEqual(image.read(len(data), 1), b"")
            self.assertEqual(image.read(1, 0), b"")
            for offset, length in ((-1, 1), (0, -1), (len(data)+1, 0), (0, 64*1024**2+1)):
                with self.assertRaises(ValueError):
                    image.read(offset, length)
            image.restore(self.output)
            self.assertEqual(self.output.read_bytes(), data)
        with self.assertRaises(ValueError):
            pq.Image(self.package, expected_hash="0"*64)

    def test_reject_corruption_and_truncation(self):
        self.raw.write_bytes(b"GGUF" + b"01234" * 173)
        pq.create(self.raw, self.package)
        data = self.package.read_bytes()
        for pos in (0, 8, 12, 20, pq.HEADER.size, -1, None):
            with self.subTest(pos=pos):
                corrupted = bytearray(data)
                if pos is None:
                    corrupted.pop()
                else:
                    corrupted[pos] ^= 1
                self.package.write_bytes(corrupted)
                with self.assertRaises((ValueError, zstd.ZstdError)):
                    with closing(pq.Image(self.package)) as image:
                        image.restore(self.output)
                self.assertFalse(self.output.exists())

    def test_no_overwrite(self):
        self.raw.write_bytes(b"GGUFok")
        with self.assertRaises(ValueError):
            pq.create(self.raw, self.package, expected_hash="0"*64)
        self.assertFalse(self.package.exists())
        pq.create(self.raw, self.package)
        with self.assertRaises(FileExistsError):
            pq.create(self.raw, self.package)
        with closing(pq.Image(self.package)) as image:
            with self.assertRaises(FileExistsError):
                image.restore(self.raw)
        self.assertEqual(self.raw.read_bytes(), b"GGUFok")

    def test_codecs_and_limits(self):
        for width in pq.WIDTHS:
            for n in (1, width-1, width, width+1, 9937):
                data = bytes(i%251 for i in range(n))
                self.assertEqual(pq.unshuffle(pq.shuffle(data, width), width), data)
        blob = zstd.compress(b"z" * 2048)
        for mode, payload, expected in ((7, blob, 2048), (1, blob, 1000), (1, blob + blob, 2048)):
            with self.assertRaises(ValueError):
                pq.unpack(mode, payload, expected)

    def test_invalid_source(self):
        self.raw.write_bytes(b"old format")
        with self.assertRaises(ValueError):
            pq.create(self.raw, self.package)
        self.assertFalse(self.package.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
