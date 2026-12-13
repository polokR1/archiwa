"""Compare local llama-bench Vulkan and CPU without changing the agent or model."""
import argparse
import ctypes as c
from hashlib import file_digest
import json
from pathlib import Path
import subprocess
import tempfile
import time

KNOWN = {
    "7485fe6f11af29433bc51cab58009521f205840f5b4ae3a32fa7f92e8534fdf5": "Qwen3-4B-Q4_K_M",
    "d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785": "Qwen3-8B-Q4_K_M",
}


class Memory(c.Structure):
    _fields_ = [(name, c.c_ulonglong) for name in ("total", "free", "used")]


def check(status):
    if status:
        raise RuntimeError(f"NVML error {status}")


def measure(command, nvml, device):
    def used():
        sample = Memory()
        check(nvml.nvmlDeviceGetMemoryInfo(device, c.byref(sample)))
        return sample.used / 2**20

    initial = peak = used()
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        with subprocess.Popen(command, stdout=output, stderr=errors) as process:
            try:
                until = time.monotonic() + 300
                while process.poll() is None:
                    peak = max(peak, used())
                    if time.monotonic() > until:
                        raise TimeoutError("llama-bench timeout")
                    time.sleep(0.05)
            finally:
                if process.poll() is None:
                    process.kill()
        errors.seek(0)
        if process.returncode:
            raise RuntimeError(errors.read().decode(errors="replace")[-1600:])
        output.seek(0)
        row, = json.load(output)
        return {"baseline_mib": round(initial, 1), "peak_device_mib": round(peak, 1),
                "delta_mib": round(peak - initial, 1), "tokens_s": round(row["avg_ts"], 3),
                "samples": row["samples_ts"], "commit": row["build_commit"]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("bench", type=Path)
    parser.add_argument("model", type=Path)
    parser.add_argument("results", type=Path)
    parser.add_argument("--device", default="Vulkan1")
    parser.add_argument("--layers", type=int, default=6)
    parser.add_argument("--depth", type=int, default=512)
    args = parser.parse_args()
    with args.model.open("rb") as stream:
        digest = file_digest(stream, "sha256").hexdigest()
    model = KNOWN[digest]
    nvml = c.WinDLL("nvml.dll", winmode=0x800)
    check(nvml.nvmlInit_v2())
    device = c.c_void_p()
    try:
        check(nvml.nvmlDeviceGetHandleByIndex_v2(0, c.byref(device)))
        name = c.create_string_buffer(96)
        check(nvml.nvmlDeviceGetName(device, name, len(name)))
        listing = subprocess.run([args.bench, "--list-devices"], capture_output=True, check=True)
        if args.device.encode() + b": " + name.value not in listing.stdout + listing.stderr:
            raise ValueError("Selected Vulkan device must match the first NVML device")
        rows = []
        for layers, cache in [(0, "f16"), (args.layers, "f16"), (args.layers, "q8_0"), (0, "q8_0")]:
            command = [args.bench, "--offline", "-m", args.model, "-dev", args.device if layers else "none",
                       "-ngl", str(layers), "-t", "6", "-fa", "on", "-ctk", cache, "-ctv", cache,
                       "-p", "0", "-n", "32", "-d", str(args.depth), "-r", "2", "-o", "json"]
            row = {"model": model, "gpu": name.value.decode(), "layers": layers, "cache": cache,
                   "depth": args.depth, "threads": 6, "tokens": 32, **measure(command, nvml, device)}
            rows.append(row)
            print(row, flush=True)
            args.results.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    finally:
        nvml.nvmlShutdown()


if __name__ == "__main__":
    main()
