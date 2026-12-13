"""Exercise the local desktop companion and real agent. Requires the sibling install."""
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "memory"))
import chat

chat.configure()
root = chat.tk.Tk()
app = chat.Chat(root)
if "--8b" in sys.argv:
    assert chat.LARGE.is_file(), "Missing 8B model"
    app.model.current(1)
print(app.model.get(), flush=True)
app.example.invoke()
started = time.monotonic()
sent = False
try:
    while time.monotonic() - started < 340:
        root.update()
        text = app.log.get("1.0", "end")
        if "Nie udało się dokończyć" in text:
            raise RuntimeError(text)
        if not app.send.instate(["disabled"]):
            if not sent:
                assert "Latarnia" in app.input.get()
                app.send.invoke()
                sent = True
            else:
                reply = text.split("Fragmenty przekazane modelowi")[0]
                print(text, app.status.cget("text"), flush=True)
                assert "BURSZTYN-7249" in reply and "knowledge/Przyklad.md" in text
                size = (chat.ROOT / "memory" / "Przyklad.md").stat().st_size
                assert f"{size} B" in app.status.cget("text") and "bloki  1 " in app.status.cget("text")
                print("GUI + LocalDev AI + PQMEM: PASS", flush=True)
                break
        time.sleep(0.05)
    else:
        raise TimeoutError("No reply from the chat window")
finally:
    app.close()
    if app.worker:
        root.mainloop()
