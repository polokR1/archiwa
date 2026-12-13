"""Independent format readers plus regression tests of the Windows archive engine."""
import bz2
from compression import zstd
import gzip
from hashlib import sha1, sha256
import io
import lzma
from pathlib import Path
import random
import struct
import subprocess
import tarfile
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
ENGINE = ROOT / "build" / "verify-engine.exe"

def fixture_wim(target, data=b"abc123"):
    """Build a minimal uncompressed WIM without Windows capture privileges."""
    def resource(data, pos, metadata=0):
        return struct.pack("<QQQ", len(data) | (metadata << 57), pos, len(data))
    def entry(name, content=None, child=0):
        n = name.encode("utf-16le")
        length = (102 + len(n) + 2 + 7) & ~7
        return (struct.pack("<QIIQ40x20s12xHHH", length, 16 if child else 32, 0xffffffff, child,
                            sha1(content).digest() if content else bytes(20), 0, 0, len(n)) + n).ljust(length,b"\0")
    end = bytes(8)
    root = struct.pack("<II", 8, 0) + entry("", child=120) + end
    folder = entry("test", child=1)
    meta = root + entry("test", child=len(root) + len(folder) + 8) + end + entry("hello.txt", data) + end
    def lookup(content, pos, metadata):
        return resource(content, pos, metadata) + struct.pack("<HI", 1, 1) + sha1(content).digest()
    table = lookup(meta, 208+len(data), 1) + lookup(data, 208, 0)
    offset = 208 + len(data) + len(meta)
    xml = ('\ufeff<WIM><TOTALBYTES>%d</TOTALBYTES><IMAGE INDEX="1"><NAME>Test</NAME>'
           '<DIRCOUNT>1</DIRCOUNT><FILECOUNT>1</FILECOUNT><TOTALBYTES>%d</TOTALBYTES>'
           '<HARDLINKBYTES>0</HARDLINKBYTES></IMAGE></WIM>' % (offset+len(table),len(data))).encode("utf-16le")
    header = struct.pack("<8sIIII16sHHI",b"MSWIM",208,0x10d00,0x80,0,bytes(range(16)),1,1,1)
    header += resource(table,offset,1) + resource(xml,offset+len(table),1)
    target.write_bytes(header.ljust(208,b"\0") + data + meta + table + xml)


class Formats(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(dir=ROOT / "build")
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.data = random.Random(18).randbytes(177715) + b"defgh"*103000
        self.src = self.root / "łódź.txt"
        self.src.write_bytes(self.data)
        self.folder = self.root / "Dane"
        self.folder.mkdir()
        (self.folder/"raport.txt").write_bytes(self.data)
        (self.folder/"pusty").mkdir()

    def engine(self, *args, fail=False):
        result = subprocess.run([ENGINE, *args], timeout=35, capture_output=True)
        self.assertEqual(result.returncode, int(fail), (args,result.stderr))
        self.assertFalse(list(self.root.glob(".archiwa-*")))
        return result.stdout.strip()

    def roundtrip(self, package, output, passwords=()):
        self.engine("list", package)
        self.engine("test", package, *passwords)
        self.engine("unpack", package, output, *passwords)

    def test_zip64(self):
        for fmt in ("zip64","aes64"):
            source = self.root/(fmt+".zip")
            self.engine("pack",source,fmt,self.src)
            self.assertIn(b"PK\x06\x06", source.read_bytes())
            with zipfile.ZipFile(source) as z:
                self.assertEqual(z.getinfo(self.src.name).file_size,len(self.data))
                if fmt=="zip64":
                    self.assertEqual(z.read(self.src.name),self.data)
            self.roundtrip(source,self.root/fmt,["test-password"] if fmt=="aes64" else ())
            self.assertEqual((self.root/fmt/self.src.name).read_bytes(),self.data)

    def test_tars(self):
        for fmt in ("tar","tar.bz2","tar.xz","tar.zst","tar.gz","tar.lz4"):
            with self.subTest(fmt=fmt):
                source = self.root/("test."+fmt)
                self.engine("pack",source,fmt,self.folder,self.src)
                if fmt!="tar.lz4":
                    with tarfile.open(source) as tar:
                        self.assertEqual(tar.extractfile(self.src.name).read(),self.data)
                        self.assertTrue(tar.getmember("Dane/pusty").isdir())
                self.roundtrip(source,self.root/fmt)
                self.assertEqual((self.root/fmt/self.src.name).read_bytes(),self.data)
                self.assertTrue((self.root/fmt/"Dane"/"pusty").is_dir())
                for alias in {"tar.gz":["tgz"],"tar.bz2":["tbz","tbz2"],"tar.xz":["txz"],
                              "tar.zst":["tzst"]}.get(fmt,[]):
                    renamed=self.root/("test."+alias)
                    renamed.write_bytes(source.read_bytes())
                    self.engine("test",renamed)

    def test_streams(self):
        for fmt,decoder in (("gz",gzip.decompress),("xz",lzma.decompress),("bz2",bz2.decompress),
                            ("zst",zstd.decompress),("lz4",None)):
            with self.subTest(fmt=fmt):
                source = self.root/(self.src.name+"."+fmt)
                self.engine("pack",source,fmt,self.folder,fail=True)
                self.engine("pack",source,fmt,self.folder,self.src,fail=True)
                self.engine("pack",source,fmt,self.src)
                if decoder:
                    self.assertEqual(decoder(source.read_bytes()),self.data)
                self.roundtrip(source,self.root/fmt)
                self.assertEqual((self.root/fmt/self.src.name).read_bytes(),self.data)
                frame=source.read_bytes()
                source.write_bytes(frame*2)
                self.engine("unpack",source,self.root/("double-"+fmt))
                self.assertEqual((self.root/("double-"+fmt)/self.src.name).read_bytes(),self.data*2)
                for bad in (frame[:50],frame[:-1],frame+frame[:-3],b"not compressed!",b""):
                    source.write_bytes(bad)
                    broken=self.root/("broken-"+fmt)
                    self.engine("unpack",source,broken,fail=True)
                    self.assertFalse(broken.exists())

    def test_empty_streams(self):
        self.src.write_bytes(b"")
        for fmt in ("gz","xz","bz2","zst","lz4"):
            with self.subTest(fmt=fmt):
                source=self.root/("zero."+fmt)
                self.engine("pack",source,fmt,self.src)
                self.roundtrip(source,self.root/fmt)
                self.assertEqual((self.root/fmt/"zero").read_bytes(),b"")

    def test_stream_name_and_integrity(self):
        package=self.root/"note.txt.gz"
        with gzip.GzipFile(filename="../../other.txt", mode="wb", fileobj=(out:=io.BytesIO())) as gz:
            gz.write(b"text")
        package.write_bytes(out.getvalue())
        self.roundtrip(package,self.root/"one")
        self.assertEqual((self.root/"one"/"note.txt").read_bytes(),b"text")
        data=bytearray(package.read_bytes())
        data[-8]^=1
        package.write_bytes(data)
        self.engine("test",package,fail=True)
        nested=self.root/"data.zip.xz"
        with zipfile.ZipFile(buf:=io.BytesIO(),"w") as archive:
            archive.writestr("a",b"data")
        nested.write_bytes(lzma.compress(buf.getvalue()))
        self.roundtrip(nested,self.root/"two")
        self.assertEqual((self.root/"two"/"data.zip").read_bytes(),buf.getvalue())

    def test_pqa(self):
        package=self.root/"próba.pqa"
        self.engine("pack",package,"pqa",self.src,self.folder)
        blob=package.read_bytes()
        magic,size,digest=struct.unpack_from("<8sQ32s",blob)
        self.assertEqual(magic,b"PQPARCH1")
        pos=48
        data=bytearray()
        while pos<len(blob):
            length,=struct.unpack_from("<I",blob,pos)
            pos+=4
            data.extend(zstd.decompress(blob[pos:pos+length]))
            pos+=length
        self.assertEqual((pos,len(data),sha256(data).digest()),(len(blob),size,digest))
        with tarfile.open(fileobj=io.BytesIO(data)) as tar:
            self.assertEqual(tar.extractfile(self.src.name).read(),self.data)
        self.roundtrip(package,self.root/"out")
        self.assertEqual((self.root/"out"/self.src.name).read_bytes(),self.data)
        for pos in (0,8,16,48,153,-3,None):
            with self.subTest(pos=pos):
                damage=bytearray(blob)
                if pos is None:
                    damage.extend(b"extra")
                else:
                    damage[pos]^=7
                package.write_bytes(damage)
                self.engine("test",package,fail=True)
                self.engine("unpack",package,self.root/"oops",fail=True)
                self.assertFalse((self.root/"oops").exists())

    def test_parts(self):
        for mode in ("zip","7z"):
            with self.subTest(mode=mode):
                source=self.root/("źródło."+mode)
                self.engine("pack",source,mode,self.src,self.folder)
                target=self.root/(mode+".parts")
                self.engine("split",source,target,"9999999",fail=True)
                self.engine("split",source,target,"1",fail=True)
                self.engine("split",source,target,"32768")
                self.engine("split",source,target,"32768",fail=True)
                parts=sorted(target.iterdir())
                self.assertGreater(len(parts),3)
                self.assertEqual(b"".join(p.read_bytes() for p in parts),source.read_bytes())
                self.engine("list",parts[1],fail=True)
                self.roundtrip(parts[0],self.root/mode)
                self.assertEqual((self.root/mode/self.src.name).read_bytes(),self.data)
                last=parts[-1].rename(target/"last")
                self.engine("test",parts[0],fail=True)
                last.rename(parts[-1])
                parts[1].rename(target/"gap")
                self.engine("unpack",parts[0],self.root/"incomplete",fail=True)
                self.assertFalse((self.root/"incomplete").exists())

    def test_recover(self):
        package=self.root/"broken.zip"
        output=self.root/"rebuilt.zip"
        with zipfile.ZipFile(package,"w",compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("notes/txt.txt",b"correct")
            z.writestr(self.src.name,self.data)
        data=package.read_bytes()
        broken=data[:data.index(b"PK\x01\x02")]
        package.write_bytes(broken)
        self.engine("recover",package,output)
        self.assertEqual(package.read_bytes(),broken)
        with zipfile.ZipFile(output) as z:
            self.assertEqual(z.read(self.src.name),self.data)
            self.assertEqual(z.read("notes/txt.txt"),b"correct")
        self.engine("recover",package,output,fail=True)
        self.engine("recover",package,package,fail=True)
        for pos in (14,broken.index(b"PK\x03\x04",4),100):
            truncated=bytearray(broken)
            truncated[pos]^=8
            package.write_bytes(truncated)
            self.engine("recover",package,self.root/"bad.zip",fail=True)
            self.assertFalse((self.root/"bad.zip").exists())
        with zipfile.ZipFile(package,"w") as z:
            z.writestr("../outside",b"bad")
        self.engine("recover",package,self.root/"bad.zip",fail=True)

    def test_recover_native(self):
        for fmt in ("zip","zip64","aes"):
            with self.subTest(fmt=fmt):
                source=self.root/(fmt+".zip")
                output=self.root/("recovered-"+fmt+".zip")
                self.engine("pack",source,fmt,self.folder,self.src)
                blob=source.read_bytes()
                broken=blob[:blob.index(b"PK\x01\x02")]
                source.write_bytes(broken)
                self.engine("recover",source,output,fail=fmt=="aes")
                if fmt!="aes":
                    with zipfile.ZipFile(output) as z:
                        self.assertEqual(z.read(self.src.name),self.data)
                        self.assertEqual(z.read("Dane/raport.txt"),self.data)
                        self.assertTrue(z.getinfo("Dane/pusty/").is_dir())
                source.write_bytes(broken[:-9])
                self.engine("recover",source,self.root/"cut.zip",fail=True)

    def test_cab(self):
        archive=self.root/"test.cab"
        subprocess.run(["makecab.exe","Dane\\raport.txt",archive.name],cwd=self.root,capture_output=True,check=True)
        self.roundtrip(archive,self.root/"out")
        self.assertEqual((self.root/"out"/"raport.txt").read_bytes(),self.data)

    def test_iso(self):
        archive=self.root/"test.iso"
        self.engine("pack",archive,"iso 9660",self.folder,self.src)
        self.assertEqual(archive.read_bytes()[32769:32774],b"CD001")
        self.roundtrip(archive,self.root/"out")
        self.assertEqual((self.root/"out"/self.src.name).read_bytes(),self.data)
        self.assertEqual((self.root/"out"/"Dane"/"raport.txt").read_bytes(),self.data)
        long_name=self.root/("x"*70+".txt")
        long_name.write_bytes(b"ok")
        self.engine("pack",self.root/"long.iso","iso 9660",long_name,fail=True)

    def test_wim(self):
        archive=self.root/"test.wim"
        fixture_wim(archive,self.data)
        self.roundtrip(archive,self.root/"out")
        self.assertEqual((self.root/"out"/"1"/"test"/"hello.txt").read_bytes(),self.data)
        blob=bytearray(archive.read_bytes())
        blob[210]^=1
        archive.write_bytes(blob)
        self.engine("unpack",archive,self.root/"corrupt",fail=True)
        self.assertFalse((self.root/"corrupt").exists())


if __name__=="__main__":
    unittest.main(verbosity=2)
