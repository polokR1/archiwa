from pathlib import Path
import tempfile, subprocess, zipfile, time
root=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(dir=root / "build") as directory:
    src=Path(directory)/"big.bin"
    size=2**32+32768
    with src.open("wb") as file:
        file.seek(size-4)
        file.write(b"TAIL")
    out=Path(directory)/"wide.zip"
    start=time.monotonic()
    exe=root/"build"/"verify-engine.exe"
    subprocess.run([exe,"pack",out,"zip",src],check=True,timeout=240)
    with zipfile.ZipFile(out) as z:
        assert z.getinfo(src.name).file_size == size
        with z.open(src.name) as f:
            seen=0
            while payload:=f.read(4*1024**2):
                seen+=len(payload)
                if seen==size:
                    assert payload.endswith(b"TAIL")
            assert seen==size
    subprocess.run([exe,"test",out],check=True,timeout=180)
    print("Automatic ZIP64 verified",size,"bytes, zip size",out.stat().st_size,"elapsed",round(time.monotonic()-start,1))
