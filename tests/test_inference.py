"""Local-only integration checks. Uses the real LocalDev store and synthetic model replies."""
from contextlib import closing, ExitStack
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "memory"))
import chat
chat.configure()
import inference
from localdev import ask
from pqmodel import create


class Tests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.model = self.folder / "test.gguf"
        self.model.write_bytes(b"GGUFfixture")

    def test_select_by_total_latency_and_correctness(self):
        def row(mode, initial, seconds, layers=0):
            return {"model_b": 4, "mode": mode, "startup_seconds": initial, "gpu_layers": layers,
                    "samples": [{"question": i, "seconds": seconds, "hit": True} for i in range(5)]}
        cpu = row("cpu", 2, 6)
        gpu = row("vulkan", 12, 2, 14)
        slow = row("vulkan10", 50, 1, 15)
        path = self.folder / "test.json"
        def select():
            path.write_text(json.dumps([slow, gpu, cpu]), encoding="utf-8")
            return inference.preferred_backend(4, [path])
        self.assertEqual(select(), "vulkan")
        self.assertEqual(inference.preferred_backend(8, [path]), "cpu")
        gpu["samples"][2]["hit"] = False
        self.assertEqual(select(), "cpu")
        slow["startup_seconds"] = 1
        self.assertEqual(select(), "vulkan10")
        slow["samples"].pop()
        self.assertEqual(select(), "cpu")
        path.write_text("invalid", encoding="utf-8")
        self.assertEqual(inference.preferred_backend(4, [path]), "cpu")

    def test_fallback_is_visible_and_history_is_preserved(self):
        answers = []
        def record(answer, sources):
            answers.append(answer)
        with (closing(chat.Snapshot(chat.EXAMPLE)) as snapshot,
              patch.object(inference, "preferred_backend", return_value="vulkan"),
              patch.object(inference.VulkanModel, "start", side_effect=inference.UserError("No GPU")),
              patch.object(inference.LocalModel, "start"),
              patch.object(inference.LocalModel, "respond", return_value={"reply":"próba"}) as reply):
            ask(snapshot, ["Latarnia", "Kiedy odbędzie się przegląd?"], self.folder, self.model, deliver=record)
            self.assertTrue(all(x["fallback"] and x["backend"] == "cpu" for x in answers))
            self.assertEqual(len(answers), 2)
            self.assertIn("knowledge/Przyklad.md", answers[0]["sources"][0])
            self.assertEqual(reply.call_args.args[0][-2], {"role":"assistant", "content":"próba"})
            with self.assertRaises(inference.UserError):
                ask(snapshot, ["Latarnia"], self.folder, self.model, backend="vulkan")

    def test_forbid_write_action(self):
        with (closing(chat.Snapshot(chat.EXAMPLE)) as snapshot,
              patch.object(inference.LocalModel, "start"),
              patch.object(inference.LocalModel, "respond", return_value={"reply":"ok", "action":"remember"})):
            with self.assertRaises(inference.UserError):
                ask(snapshot, ["Latarnia"], self.folder, self.model, backend="cpu")

    def test_refuse_unknown_packed_model(self):
        out = self.folder / "not-approved.pqmodel"
        create(self.model, out)
        with ExitStack() as stack:
            with self.assertRaises(ValueError):
                inference.prepare_model(out, self.folder, stack)
        self.assertFalse((self.folder / "model.gguf").exists())

    def test_temporary_model_path_is_canonical_and_verified(self):
        out = self.folder / "test.pqmodel"
        info = create(self.model, out)
        sub = self.folder / "child"
        sub.mkdir()
        with ExitStack() as stack, patch.dict(inference.KNOWN, {info["sha256"]: (4, info["source_bytes"])}):
            restored, size = inference.prepare_model(out, sub / "..", stack)
            self.assertEqual(restored, self.folder.resolve() / "model.gguf")
            self.assertEqual(size, 4)
            self.assertEqual(restored.read_bytes(), self.model.read_bytes())

    def test_refuse_changed_gpu_release(self):
        path = self.folder / "fake.zip"
        path.write_bytes(b"bad")
        with patch.object(inference, "VULKAN", path), self.assertRaises(inference.UserError):
            inference.unpack_runtime(self.folder)
        self.assertFalse((self.folder / "llama-server.exe").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
