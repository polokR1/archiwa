"""Opt-in PQMEM bridge to LocalDev AI and the AI-FS experiment. All paths are host-selected."""
import argparse
from contextlib import closing, ExitStack
import json
import os
from pathlib import Path
import sys
import tempfile
from time import perf_counter
import zipfile

from pqmem import CHUNK, Snapshot, object_name, path_key, require


def export_approved(volume, paths, output):
    """Export only current approved text documents from one consistent AI-FS read transaction."""
    require(volume.chunk_bytes == CHUNK and 1 <= len(paths) <= 256)
    target = Path(output).absolute()
    require(target.suffix.lower() == ".pqmem" and not target.exists())
    require(not volume.db.in_transaction)
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        pending = Path(tmp) / "pending.pqmem"
        files, used, names = [], set(), set()
        volume.db.execute("BEGIN")
        try:
            with zipfile.ZipFile(pending, "x", allowZip64=False) as package:
                total = 0
                for path in paths:
                    key = path_key(path)
                    require(key not in names)
                    names.add(key)
                    info = volume.stat(path)
                    total += info["size"]
                    require(0 < info["size"] <= 2 * 1024**2 and total <= 64 * 1024**2)
                    data = volume.manifest(path)
                    file = {k: info[k] for k in ("path", "size", "sha256")}
                    file["blocks"] = []
                    for block in data["objects"]:
                        digest = block["sha256"]
                        file["blocks"].append(digest)
                        if digest not in used:
                            # The host, never the model, resolves verified local object paths.
                            with volume._object_path(digest).open("rb") as source:
                                payload = source.read(block["stored_bytes"] + 1)
                            require(len(payload) == block["stored_bytes"])
                            package.writestr(object_name(digest), payload)
                            used.add(digest)
                    files.append(file)
                package.writestr("poloqp.json", json.dumps(
                    {"format": "PQMEM1", "block_bytes": CHUNK, "files": files},
                    ensure_ascii=False, separators=(",", ":")).encode())
        finally:
            volume.db.rollback()
        with closing(Snapshot(pending)) as snapshot:
            snapshot.index()
            digest = snapshot.manifest_hash
        # Windows rename is no-replace and also works on volumes without hard links.
        if os.name == "nt":
            pending.rename(target)
        else:
            target.hardlink_to(pending)
        return digest


def local_tools(snapshot, prefixes):
    from agent_tools import AgentTools

    class ReadOnlyTools(AgentTools):
        NAMES = ("fs_context",)

        def call(self, name, arguments):
            require(name in self.NAMES, "Pamięć jest dostępna tylko do wyszukiwania.")
            return super().call(name, arguments)

    return ReadOnlyTools(snapshot, actor="LocalDev AI", read_prefixes=prefixes, write_prefixes=[])


def session_store(snapshot, database):
    from localdev_agent.memory import MemoryStore
    tools = local_tools(snapshot, ["knowledge", "memory"])

    class ArchiveSearch(MemoryStore):
        def search(self, text):
            hits = tools.call("fs_context", {"query": text, "limit": 4, "budget_bytes": 3072})
            self.last_hits = hits
            self.excerpts = [{"id": f'{snapshot.manifest_hash}:{item["path"]}:{item["byte_start"]}-{item["byte_end"]}',
                     "kind": "document", "title": item["path"], "excerpt": item["text"]}
                    for item in hits["items"]]
            return self.excerpts

    return ArchiveSearch(database)


def ask(snapshot, questions, runtime, model_file, *, deliver=None, backend="auto", ready=None):
    from inference import ReadOnlyChat, VulkanModel, LocalModel, preferred_backend, prepare_model, UserError
    import subprocess
    require(backend in ("auto", "cpu", "vulkan", "vulkan10"))
    started = perf_counter()
    with tempfile.TemporaryDirectory(prefix="poloqp-pqmem-") as directory, ExitStack() as stack:
        store = session_store(snapshot, Path(directory) / "session.sqlite3")
        path, size = prepare_model(model_file, Path(directory), stack)
        mode = preferred_backend(size) if backend == "auto" else backend
        fallback = False
        while True:
            engine = VulkanModel if mode.startswith("vulkan") else LocalModel
            model = stack.enter_context(closing(engine(store, runtime)))
            if mode == "vulkan10":
                model.threads = 10
            model.configure(str(path))
            try:
                model.start()
                break
            except (OSError, UserError, subprocess.SubprocessError, zipfile.BadZipFile):
                if mode == "cpu" or backend != "auto":
                    raise
                model.close()
                mode, fallback = "cpu", True
        status = {"backend": mode, "gpu_layers": getattr(model, "offloaded", 0),
                  "startup_seconds": round(perf_counter()-started, 2), "fallback": fallback}
        if ready:
            ready(status)
        chat = ReadOnlyChat(store, model)
        for question in questions:
            if not question.strip():
                return
            chat.chat(question)
            last = store.recent_messages(1)[0]
            answer = {"reply": last["content"], "sources": [s["id"] for s in store.excerpts],
                      "context_bytes": store.last_hits["content_bytes"],
                      "blocks_read": store.last_hits.get("blocks_read", 0),
                      **status, "seconds": model.last_seconds}
            if deliver is None:
                print(json.dumps(answer, ensure_ascii=False, indent=2), flush=True)
            else:
                deliver(answer, store.last_hits["items"])


def interactive():
    while True:
        try:
            yield input("Pytanie do LocalDev AI (Enter kończy sesję) > ")
        except EOFError:
            return


def main():
    parser = argparse.ArgumentParser(description="Odczyt pamięci PQMEM w osobnej sesji LocalDev AI.")
    parser.add_argument("archive", type=Path)
    parser.add_argument("--project", type=Path, required=True, help="Zaufany katalog źródeł LocalDev AI")
    parser.add_argument("--manifest-sha256")
    parser.add_argument("--question", action="append")
    parser.add_argument("--model", type=Path)
    parser.add_argument("--backend", choices=["auto", "cpu", "vulkan", "vulkan10"], default="auto")
    parser.add_argument("--runtime", type=Path)
    parser.add_argument("--export-volume", type=Path)
    parser.add_argument("--path", action="append")
    args = parser.parse_args()
    project = args.project.resolve(strict=True)
    sys.dont_write_bytecode = True
    sys.path[:0] = [str(project / "experiments" / "ai-fs"), str(project / "agent")]
    if args.export_volume:
        from poloqpfs import Volume
        require(args.path and not args.question)
        with Volume(args.export_volume) as volume:
            print(export_approved(volume, args.path, args.archive))
        return
    require(not args.path)
    model = args.model or project / "work" / "ai-fs-qwen3-runtime" / "volume" / "model-r1.image.gguf"
    runtime = args.runtime or project.parent / "Program" / "model-runtime"
    with closing(Snapshot(args.archive, expected_manifest=args.manifest_sha256)) as snapshot:
        snapshot.index()
        print(f"PoloqP • Dokumenty {len(snapshot.files)} • Bloki {snapshot.unique} • SHA-256 manifestu {snapshot.manifest_hash}",
              flush=True)
        ask(snapshot, args.question or interactive(), runtime, model, backend=args.backend)


if __name__ == "__main__":
    main()
