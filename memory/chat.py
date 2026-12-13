"""Local desktop companion for the existing PoloqP development installation."""
from contextlib import closing
from pathlib import Path
from queue import Empty, Queue
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from localdev import ask
from pqmem import Snapshot

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parents[1] / "local AI" / "LocalDev-AI-PoloqP"
EXAMPLE = ROOT / "dist" / (ROOT / "version.txt").read_text(encoding="utf-8").strip() / "Przyklad.pqmem"
MODEL = PROJECT / "work" / "ai-fs-qwen3-runtime" / "volume" / "model-r1.image.gguf"
LARGE = ROOT / "build" / "gpu" / "Qwen3-8B-Q4_K_M.gguf"
PACKED = ROOT / "build" / "models"
BACKENDS = ("auto", "cpu", "vulkan", "vulkan10")
RUNTIME = PROJECT.parent / "Program" / "model-runtime"


def session(path, questions, results, model, backend):
    try:
        with closing(Snapshot(path)) as snap:
            snap.index()
            results.put(("opened", (len(snap.files), snap.unique)))
            ask(snap, iter(questions.get, None), RUNTIME, model, backend=backend,
                ready=lambda status: results.put(("ready", status)),
                deliver=lambda answer, excerpts: results.put(("answer", (answer, excerpts))))
    except Exception as error:
        results.put(("error", str(error)[:350]))
    finally:
        results.put(("closed", None))


class Chat:
    def __init__(self, window):
        self.window = window
        self.worker = self.questions = self.next_file = None
        self.results = Queue()
        self.closing = False
        window.title("PoloqP  •  LocalDev AI")
        window.geometry("860x650")
        window.minsize(800, 480)
        window.configure(bg="#f4f7fb")
        window.protocol("WM_DELETE_WINDOW", self.close)
        window.columnconfigure(0, weight=1)
        window.rowconfigure(2, weight=1)
        header = tk.Frame(window, bg="#143044", padx=24, pady=17)
        header.grid(row=0, column=0, sticky="ew")
        tk.Label(header, text="PoloqP   /   Pamięć LocalDev AI", bg="#143044", fg="white",
                 font=("Segoe UI Semibold", 17)).pack(side="left")
        models = [("Qwen3 4B", MODEL), ("Qwen3 8B", LARGE)]
        models.extend((f"Qwen3 {size}B · archiwum", PACKED / f"Qwen3-{size}B-Q4_K_M.pqmodel")
                      for size in (4, 8))
        self.models = [(name, path) for name, path in models if path.is_file()] or models[:1]
        self.backend = ttk.Combobox(header, state="readonly", width=19,
                                    values=["Auto · wydajność", "CPU", "Vulkan · 6 wątków", "Vulkan · 10 wątków"])
        self.backend.current(0)
        self.backend.pack(side="right")
        self.backend.bind("<<ComboboxSelected>>", self.switch_model)
        self.model = ttk.Combobox(header, state="readonly", width=22, values=[name for name, _ in self.models])
        self.model.current(0)
        self.model.pack(side="right", padx=8)
        self.model.bind("<<ComboboxSelected>>", self.switch_model)
        self.path = None
        self.selected = (0, 0)
        bar = tk.Frame(window, bg="#f4f7fb")
        bar.grid(row=1, column=0, padx=22, pady=16, sticky="ew")
        self.pick = ttk.Button(bar, text="Otwórz pamięć…", command=self.choose)
        self.pick.pack(side="left")
        self.example = ttk.Button(bar, text="Wypróbuj przykład", command=lambda: self.open(EXAMPLE))
        self.example.pack(side="left", padx=9)
        self.file = tk.Label(bar, bg="#f4f7fb", fg="#245a64", font=("Segoe UI Semibold", 10), anchor="e")
        self.file.pack(side="right", fill="x", expand=True)
        self.log = ScrolledText(window, wrap="word", relief="flat", bg="white", fg="#193242", font=("Segoe UI", 11),
                                padx=20, pady=14, spacing3=4, state="disabled", width=1, height=2)
        self.log.grid(row=2, column=0, padx=22, sticky="nsew")
        self.log.tag_configure("title", foreground="#11695d", font=("Segoe UI Semibold", 11), spacing1=10)
        self.log.tag_configure("source", foreground="#48627c", font=("Segoe UI", 10))
        self.status = tk.Label(window, text="Otwórz paczkę .pqmem lub wybierz przykład.", bg="#f4f7fb",
                               anchor="w", fg="#42576b", font=("Segoe UI", 10))
        self.status.grid(row=3, column=0, padx=22, sticky="ew", pady=9)
        footer = tk.Frame(window, bg="#f4f7fb")
        footer.grid(row=4, column=0, padx=22, pady=(0, 20), sticky="ew")
        self.send = ttk.Button(footer, text="Zapytaj", command=self.submit)
        self.send.pack(side="right", padx=(12, 0), ipady=5)
        self.input = ttk.Entry(footer, font=("Segoe UI", 11))
        self.input.pack(side="left", fill="x", expand=True, ipady=5)
        self.input.bind("<Return>", lambda _: self.submit())
        self.write("Zadaj pytanie o swoje dokumenty", "title")
        self.write("W Archiwach wybierz Nowe archiwum → PQMEM (AI). Dodaj pliki TXT lub MD w UTF-8 i zapisz paczkę.")
        self.write("Auto wybiera najszybszy zmierzony profil dla pięciu pytań. Wariant „archiwum” odtwarza GGUF w katalogu tymczasowym i wymaga dodatkowego miejsca na dysku.", "source")
        self.write("Paczka jest jawna. Rozmowa odbywa się na tym komputerze. Po zmianie paczki lub zamknięciu okna sesja jest usuwana.", "source")
        self.controls(False, True)
        window.after(100, self.poll)

    def controls(self, ready, pick):
        self.model.configure(state="readonly" if pick else "disabled")
        self.backend.configure(state="readonly" if pick else "disabled")
        for widget in (self.input, self.send):
            widget.configure(state="normal" if ready else "disabled")
        for widget in (self.pick, self.example):
            widget.configure(state="normal" if pick else "disabled")

    def write(self, text, tag=""):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n", tag)
        self.log.see("end")
        self.log.configure(state="disabled")

    def switch_model(self, event):
        if self.path and self.selected != (self.model.current(), self.backend.current()):
            if messagebox.askyesno("PoloqP", "Zmiana modelu lub profilu rozpocznie nową rozmowę. Kontynuować?"):
                self.open(self.path)
            else:
                self.model.current(self.selected[0])
                self.backend.current(self.selected[1])

    def choose(self):
        path = filedialog.askopenfilename(filetypes=[("Pamięć PoloqP", "*.pqmem")])
        if path:
            self.open(Path(path))

    def open(self, path):
        self.path = path
        self.controls(False, False)
        if self.worker:
            self.next_file = path
            self.questions.put(None)
            return
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")
        self.input.configure(state="normal")
        self.input.delete(0, "end")
        if path == EXAMPLE:
            self.input.insert(0, "Latarnia — podaj wyłącznie kod kontrolny.")
        self.input.configure(state="disabled")
        self.file.configure(text=path.name[:44])
        self.status.configure(text="Sprawdzam bloki i przygotowuję indeks…")
        self.questions = Queue()
        self.selected = (self.model.current(), self.backend.current())
        model = self.models[self.selected[0]][1]
        self.worker = threading.Thread(target=session, args=(path, self.questions, self.results, model, BACKENDS[self.selected[1]]))
        self.worker.start()

    def submit(self):
        text = self.input.get().strip()
        if not text or self.input.instate(["disabled"]):
            return
        if len(text) > 2000:
            messagebox.showwarning("PoloqP", "Skróć pytanie do 2000 znaków.")
            return
        self.input.delete(0, "end")
        self.controls(False, False)
        self.write("Ty", "title")
        self.write(text)
        self.status.configure(text="LocalDev AI przetwarza pytanie. Pierwsze uruchomienie może potrwać ponad minutę.")
        self.questions.put(text)

    def close(self):
        if not self.worker:
            self.window.destroy()
            return
        self.closing = True
        self.next_file = None
        self.controls(False, False)
        self.questions.put(None)
        self.status.configure(text="Kończę bieżące obliczenia i zamykam sesję…")

    def poll(self):
        try:
            while True:
                event, value = self.results.get_nowait()
                if event == "closed":
                    self.worker = None
                    if self.closing:
                        self.window.destroy()
                        return
                    if self.next_file:
                        path, self.next_file = self.next_file, None
                        self.open(path)
                    else:
                        self.controls(False, True)
                elif self.closing:
                    continue
                elif event == "error":
                    self.write("Nie udało się dokończyć operacji", "title")
                    self.write(value)
                    self.status.configure(text="Sprawdź paczkę i instalację LocalDev AI. Otwórz paczkę ponownie.")
                elif event == "opened":
                    self.write(f"Dokumenty w paczce  {value[0]}     •     Unikatowe bloki  {value[1]}", "title")
                    self.write("Indeks jest gotowy. Pod odpowiedzią zobaczysz fragmenty wysłane do modelu.", "source")
                    self.status.configure(text="Uruchamiam model lokalnie. Pytanie możesz wpisać już teraz.")
                    self.controls(True, True)
                    self.input.focus_set()
                elif event == "ready":
                    profile = "CPU" if not value["gpu_layers"] else f'Vulkan · GPU {value["gpu_layers"]} warstw'
                    if value["fallback"]:
                        profile = "Vulkan niedostępny · uruchomiono CPU"
                    self.write(f'{profile}   •   Start modelu {value["startup_seconds"]} s', "source")
                    if not self.input.instate(["disabled"]):
                        self.status.configure(text="Model gotowy. Sesja lokalna.")
                elif event == "answer":
                    answer, excerpts = value
                    self.write("LocalDev AI", "title")
                    self.write(answer["reply"])
                    self.write("Fragmenty przekazane modelowi" if excerpts else "Brak pasujących źródeł w paczce.", "title")
                    for item in excerpts:
                        self.write(f'{item["path"]}   •   bajty {item["byte_start"]}–{item["byte_end"]-1}', "source")
                        self.write(item["text"], "source")
                    self.status.configure(text=f'Odczytane bloki  {answer["blocks_read"]}     •     Treść  {answer["context_bytes"]} B     •     Czas modelu  {answer["seconds"]} s')
                    self.controls(True, True)
                    self.input.focus_set()
        except Empty:
            pass
        self.window.after(100, self.poll)


def configure():
    sys.dont_write_bytecode = True
    sys.path[:0] = [str(PROJECT / "experiments" / "ai-fs"), str(PROJECT / "agent"),
                    str(PROJECT / ".venv" / "Lib" / "site-packages")]


if __name__ == "__main__":
    configure()
    window = tk.Tk()
    Chat(window)
    window.mainloop()
