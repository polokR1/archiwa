"""Pack, verify and time range reads and restoration on the two known local models."""
from contextlib import closing
from hashlib import file_digest
import json
from pathlib import Path
import random
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "memory"))
from pqmodel import Image, SIZE, create, check
from bench_gpu import KNOWN


def trial(model, archive, expected):
    start = perf_counter()
    if archive.exists():
        raise FileExistsError("Use a fresh destination for a new compression trial.")
    row = create(model, archive, expected_hash=expected)
    row["pack_and_verify_s"] = round(perf_counter()-start, 3)
    with closing(Image(archive, expected_hash=expected)) as image, model.open("rb") as original:
        rng = random.Random(24)
        offsets = [rng.randrange(0, image.size - 4096) for _ in range(64)]
        offsets.extend([0, SIZE-1, image.size-4096])
        seconds = 0
        for offset in offsets:
            original.seek(offset)
            data = original.read(4096)
            start = perf_counter()
            match = image.read(offset, 4096)
            seconds += perf_counter() - start
            check(match == data, "Range mismatch")
        row.update(read_requests=len(offsets), bytes_per_read=4096, blocks_loaded=image.blocks_read,
                   mean_read_ms=round(seconds*1000/len(offsets), 3))
        with tempfile.TemporaryDirectory(dir=archive.parent) as tmp:
            start = perf_counter()
            target = image.restore(Path(tmp) / "restored.gguf")
            row["restore_seconds"] = round(perf_counter()-start, 3)
            with target.open("rb") as stream:
                row["restored_sha256"] = file_digest(stream, "sha256").hexdigest()
            check(row["restored_sha256"] == expected)
    return row


if __name__ == "__main__":
    output = ROOT / "build" / "models"
    output.mkdir(exist_ok=True)
    for digest, name in KNOWN.items():
        small = "4B" in name
        source = (ROOT.parents[1] / "local AI" / "LocalDev-AI-PoloqP" / "work" / "ai-fs-qwen3-runtime"
                  / "volume" / "model-r1.image.gguf") if small else ROOT / "build" / "gpu" / (name + ".gguf")
        row = trial(source, output / (name + ".pqmodel"), digest)
        result = json.dumps(row, indent=2)
        (output / (name + ".json")).write_text(result + "\n", encoding="utf-8")
        print(result, flush=True)
