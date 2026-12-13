"""Reversible byte shuffling experiment on an existing, unmodified GGUF."""
import sys
from collections import Counter
import argparse
from hashlib import sha256
import json
from pathlib import Path
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "memory"))
from pqmodel import SIZE, pack, unpack


def benchmark(model):
    source, decoded = sha256(), sha256()
    original = baseline = packed = 0
    encode = decode = 0.0
    choices = Counter()
    with model.open("rb") as stream:
        while data := stream.read(SIZE):
            source.update(data)
            start = time.perf_counter()
            mode, payload, control_bytes = pack(data)
            middle = time.perf_counter()
            out = unpack(mode, payload, len(data))
            stop = time.perf_counter()
            encode += middle - start
            decode += stop - middle
            if data != out:
                raise RuntimeError("Round-trip mismatch")
            decoded.update(out)
            original += len(data)
            baseline += control_bytes + 1
            packed += len(payload) + 1
            choices[mode] += 1
    return {"source_sha256": source.hexdigest(), "roundtrip_sha256": decoded.hexdigest(),
            "block_bytes": SIZE, "source_bytes": original, "baseline_bytes": baseline,
            "adaptive_bytes": packed, "method_counts": dict(choices),
            "encode_seconds": round(encode, 3), "decode_seconds": round(decode, 3),
            "savings_pct": round((1 - packed / original)*100, 4),
            "baseline_savings_pct": round((1 - baseline / original)*100, 4)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("model", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = json.dumps(benchmark(args.model), indent=2)
    print(report)
    args.output.write_text(report + "\n", encoding="utf-8")
