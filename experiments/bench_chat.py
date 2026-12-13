"""Time complete, repeatable PQMEM requests on the configured local machine."""
import argparse
from contextlib import closing, ExitStack
from hashlib import file_digest
import json
from pathlib import Path
from statistics import median
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "memory"))
import chat
chat.configure()
from inference import LocalModel, VulkanModel, LearningService, ReadOnlyChat, aifs, LARGE_HASH
from localdev import session_store

QUESTIONS = [
    ("Latarnia — podaj wyłącznie kod kontrolny.", "BURSZTYN-7249"),
    ("Kiedy odbędzie się przegląd projektu Latarnia? Podaj tylko dzień tygodnia.", "czwartek"),
    ("Jaki jest kod projektu Latarnia? Podaj tylko kod.", "BURSZTYN-7249"),
    ("Latarnia — jaki dzień tygodnia wybrano na przegląd? Odpowiedz jednym słowem.", "czwartek"),
    ("Jaki kod kontrolny ma Latarnia? Odpowiedz samym kodem.", "BURSZTYN-7249"),
]


def run(size, mode, count):
    engine = VulkanModel if mode.startswith("vulkan") else LocalModel
    service = LearningService if mode == "original" else ReadOnlyChat
    file = chat.LARGE if size == 8 else chat.MODEL

    class Measured(engine):
        threads = 10 if mode == "vulkan10" else 6
        def _request(self, method, endpoint, *, json_body=None, timeout=5):
            if json_body:
                json_body = dict(json_body, seed=123, cache_prompt=False)
            response = super()._request(method, endpoint, json_body=json_body, timeout=timeout)
            if json_body:
                data = response.json()
                self.usage = data.get("usage", {})
                self.stats = data.get("timings", {})
            return response

    times = []
    with ExitStack() as stack:
        start = perf_counter()
        if size == 8:
            stream = stack.enter_context(aifs.read_locked(aifs.local_file(file)))
            if file_digest(stream, "sha256").hexdigest() != LARGE_HASH:
                raise ValueError("Unexpected model")
        snapshot = stack.enter_context(closing(chat.Snapshot(chat.EXAMPLE)))
        snapshot.index()
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        model = stack.enter_context(closing(Measured(session_store(snapshot, folder / "base.db"), chat.RUNTIME)))
        model.configure(str(file.resolve(strict=True)))
        model.start()
        startup = perf_counter() - start
        print(size, mode, "startup", round(startup, 3), "layers", getattr(model, "offloaded", 0), flush=True)
        for i, (prompt, expected) in enumerate(QUESTIONS[:count]):
            store = session_store(snapshot, folder / f"{i}.db")
            now = perf_counter()
            service(store, model).chat(prompt)
            elapsed = perf_counter() - now
            reply = store.recent_messages(1)[0]["content"]
            row = {"question": i, "seconds": round(elapsed, 3),
                   "hit": expected.casefold() in reply.casefold() and any(
                       x["title"] == "knowledge/Przyklad.md" for x in store.excerpts),
                   "input_tokens": model.usage.get("prompt_tokens"),
                   "output_tokens": model.usage.get("completion_tokens"),
                   "prompt_ms": model.stats.get("prompt_ms"),
                   "generation_tps": model.stats.get("predicted_per_second")}
            times.append(row)
            print(row, flush=True)
        return {"model_b": size, "mode": mode, "startup_seconds": round(startup, 3),
                "gpu_layers": getattr(model, "offloaded", 0), "samples": times,
                "median_seconds": median(row["seconds"] for row in times),
                "first_seconds": round(startup + times[0]["seconds"], 3)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=int, nargs="+", choices=[4, 8], default=[4, 8])
    parser.add_argument("--modes", nargs="+", choices=["cpu", "vulkan", "vulkan10", "original"], default=["cpu", "vulkan"])
    parser.add_argument("--count", type=int, choices=range(1, 6), default=5)
    parser.add_argument("--output", type=Path, default=ROOT / "build" / "chat-speed.json")
    args = parser.parse_args()
    rows = []
    for size in args.model:
        for mode in args.modes:
            rows.append(run(size, mode, args.count))
            args.output.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
