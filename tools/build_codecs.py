"""Build pinned static archives using the MSVC environment set by build.ps1."""
from hashlib import sha256
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import urllib.request

BUILD = Path(__file__).resolve().parents[1] / "build"
CACHE = BUILD / "deps"
SOURCES = {
    "zlib-1.4": ("madler/zlib", "02dd159783677a749c04adbdd02b55b8a2bcc7e054f51b76b549199a916ad584", "LICENSE"),
    "xz-5.8.5": ("tukaani-project/xz", "7393bd41ebac79c9817547f27b599a55db5574978f5902453f5a9e6665fec789", "COPYING.0BSD"),
    "zstd-1.6.0": ("facebook/zstd", "2ba599ae2a257976278e7e71e998433a387bfd18aa7b78678229fd5d84f5e9b8", "LICENSE"),
    "bzip2-1.0.8": (None, "ab5a03176ee106d3f0fa90e381da478ddae405918153cca248e682cd0c4a2269", "LICENSE"),
    "lz4-1.11.1": ("lz4/lz4", "683fed08a844ad012196381e40badf80c0bbe4962959761416d41c9e67d77ec7", "lib/LICENSE"),
    "libarchive-3.8.11": ("libarchive/libarchive", "900fe9fc7237c2b04f090f3c3648de8fe597525771f5035016537ce2d667d12b", "COPYING"),
}


def source(name, directory):
    repo, digest, _ = SOURCES[name]
    version = name.split("-")[-1]
    archive = CACHE / (name + ".tar.gz")
    if not archive.is_file():
        base = (f"https://github.com/{repo}/releases/download/v{version}/" if repo
                else "https://sourceware.org/pub/bzip2/")
        print("Downloading", name, flush=True)
        with urllib.request.urlopen(base + archive.name, timeout=90) as response:
            data = response.read(16 * 1024**2)
        if sha256(data).hexdigest() != digest:
            raise ValueError(f"{name}: unexpected download SHA-256")
        archive.write_bytes(data)
    if sha256(archive.read_bytes()).hexdigest() != digest:
        raise ValueError(f"{archive}: checksum mismatch")
    path = directory / name
    if not (path / ".extracted").exists():
        # CLI test symlinks in zstd require elevated Windows privileges.
        subprocess.run(["tar.exe", "-xf", archive, "--exclude", "*/tests/cli-tests/*",
                        "-C", directory], check=True)
        (path / ".extracted").touch()
    return path


def run(cmd, cwd):
    with (BUILD / "codecs.log").open("a", encoding="utf-8") as log:
        print(cmd, file=log, flush=True)
        result = subprocess.run(cmd, cwd=cwd, stdout=log, stderr=subprocess.STDOUT)
    if result.returncode:
        print((BUILD / "codecs.log").read_text(errors="replace")[-3500:])
        result.check_returncode()


def build():
    CACHE.mkdir(parents=True, exist_ok=True)
    cmake = shutil.which("cmake")
    if not cmake or not shutil.which("ninja"):
        raise RuntimeError("Install Visual Studio C++ CMake tools for Windows (CMake + Ninja)")
    key = sha256(Path(__file__).read_bytes() + os.environ["INCLUDE"].encode()).hexdigest()[:10]
    root = CACHE / key
    root.mkdir(exist_ok=True)
    prefix = root / "out"
    lib = prefix / "lib"
    inc = prefix / "include"
    archives = []
    notices = []
    for name, (_, _, license_file) in SOURCES.items():
        component = name.split("-")[0]
        src = source(name, root)
        notices.extend([name, (src / license_file).read_text(encoding="utf-8", errors="replace")])
        obj = root / component
        obj.mkdir(exist_ok=True)
        if component == "libarchive":
            # Preserve file-specific copyright notices as well as COPYING.
            seen = set()
            for item in sorted((src / "libarchive").glob("*.[ch]")):
                comment = re.match(r"\s*(/\*.*?\*/)", item.read_text(errors="replace"), re.S)
                if comment and "copyright" in comment[1].lower() and comment[1] not in seen:
                    notices.append(comment[1])
                    seen.add(comment[1])
        if (obj / "complete").exists():
            continue
        print("Building", name, flush=True)
        if component == "lz4":
            files = [src / "lib" / (s + ".c") for s in ("lz4", "lz4hc", "lz4frame", "xxhash")]
            run(["cl.exe", "/nologo", "/O2", "/MT", "/c", "/D_CRT_SECURE_NO_WARNINGS", *files], obj)
            run(["lib.exe", "/nologo", "/OUT:" + str(lib / "lz4.lib"),
                 *[p.with_suffix(".obj").name for p in files]], obj)
            for name in ("lz4.h", "lz4hc.h", "lz4frame.h"):
                shutil.copyfile(src / "lib" / name, inc / name)
        elif component == "bzip2":
            files = [src / (s + ".c") for s in ("blocksort", "huffman", "crctable", "randtable",
                                                 "compress", "decompress", "bzlib")]
            run(["cl.exe", "/nologo", "/O2", "/MT", "/c", "/D_CRT_SECURE_NO_WARNINGS", *files], obj)
            run(["lib.exe", "/nologo", "/OUT:" + str(lib / "bz2.lib"),
                 *[p.with_suffix(".obj").name for p in files]], obj)
            shutil.copyfile(src / "bzlib.h", inc / "bzlib.h")
        else:
            flags = {
                "zlib": ["ZLIB_BUILD_SHARED=OFF", "ZLIB_BUILD_TESTING=OFF"],
                "xz": ["XZ_TOOL_XZ=OFF", "XZ_TOOL_XZDEC=OFF", "XZ_TOOL_LZMADEC=OFF",
                       "XZ_TOOL_LZMAINFO=OFF", "XZ_DOC=OFF", "XZ_NLS=OFF"],
                "zstd": ["ZSTD_BUILD_SHARED=OFF", "ZSTD_BUILD_PROGRAMS=OFF", "ZSTD_BUILD_TESTS=OFF",
                         "ZSTD_USE_STATIC_RUNTIME=ON"],
                "libarchive": ["MSVC_USE_STATIC_CRT=ON", "ENABLE_CNG=ON", "ENABLE_OPENSSL=OFF",
                    *["ENABLE_" + x + "=OFF" for x in ("TEST", "TAR", "CPIO", "CAT", "UNZIP",
                      "ICONV", "LIBXML2", "EXPAT", "BSDXML", "LIBB2", "PCREPOSIX", "PCRE2POSIX")]],
            }[component]
            if component == "libarchive":
                for pattern, variable in [("libz*.lib", "ZLIB_LIBRARY"), ("*lzma.lib", "LIBLZMA_LIBRARY"),
                                          ("*zstd*.lib", "ZSTD_LIBRARY"), ("bz2.lib", "BZIP2_LIBRARY"),
                                          ("lz4.lib", "LZ4_LIBRARY")]:
                    binary, = (p for p in lib.glob(pattern) if variable != "ZLIB_LIBRARY" or "zstd" not in p.name)
                    flags.append(variable + "=" + binary.as_posix())
            if component == "zstd":
                src = src / "build" / "cmake"
            run([cmake, "-G", "Ninja", "-S", src, "-B", obj, "-DCMAKE_BUILD_TYPE=Release",
                 "-DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded", "-DCMAKE_POLICY_DEFAULT_CMP0091=NEW",
                 "-DBUILD_TESTING=OFF", "-DBUILD_SHARED_LIBS=OFF",
                 "-DCMAKE_INSTALL_PREFIX=" + prefix.as_posix(), "-DCMAKE_PREFIX_PATH=" + prefix.as_posix(),
                 *["-D" + flag for flag in flags]], obj)
            run([cmake, "--build", obj, "--target", "install", "-j", "6"], obj)
        (obj / "complete").touch()
    for path in sorted(lib.glob("*.lib")):
        archives.append(str(path))
    if len(archives) != len(SOURCES):
        raise RuntimeError(f"Expected {len(SOURCES)} static libraries: {archives}")
    (BUILD / "licenses.utf16").write_bytes(("\n\n".join(notices).replace("\r\n", "\n")
        .replace("\n", "\r\n") + "\0").encode("utf-16le"))
    (BUILD / "codecs.json").write_text(json.dumps({"sources": SOURCES, "include": str(inc),
                                                   "libraries": archives}), encoding="utf-8")


if __name__ == "__main__":
    build()
