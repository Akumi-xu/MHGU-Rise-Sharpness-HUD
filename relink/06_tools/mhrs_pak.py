"""Read the KPKA entries required by the local asset build."""
import os
import struct
import zstandard as zstd


HDR = 12


ENT = 48


MAGIC = b"KPKA"


class Pak:
    def __init__(self, path):
        self.path = path
        self.size = os.path.getsize(path)
        self.f = open(path, "rb")
        magic, ver, cnt = struct.unpack("<III", self.f.read(HDR))
        if magic.to_bytes(4, "little") != MAGIC:
            raise ValueError(f"{path}: 不是 KPKA pak")
        self.version = ver
        self.count = cnt
        table = self.f.read(ENT * cnt)
        self.entries = []
        for i in range(cnt):
            b = ENT * i
            ha, hb, hc, olo, ohi, cs, _z0, us, _z1, fl, _z2, hd = struct.unpack_from("<12I", table, b)
            self.entries.append({
                "idx": i, "hashes": (ha, hb, hc, hd),
                "off": olo | (ohi << 32), "csize": cs, "usize": us, "flags": fl,
            })
        self._d = zstd.ZstdDecompressor()

    def data(self, idx):
        e = self.entries[idx]
        if e["off"] + e["csize"] > self.size:
            raise ValueError(f"idx {idx} 越界")
        self.f.seek(e["off"])
        raw = self.f.read(e["csize"])
        return self._d.decompress(raw, max_output_size=max(e["usize"], 1))

    def read(self, idx, limit=8192):
        """只解压前 limit 字节，用于快速探 magic / 头部字符串。"""
        e = self.entries[idx]
        self.f.seek(e["off"])
        raw = self.f.read(min(e["csize"], limit * 4))
        try:
            return self._d.decompressobj().decompress(raw)[:limit]
        except Exception:
            return b""
