#!/usr/bin/env python3
"""MHRS(怪物猎人崛起/曙光) romfs 的 RE Engine PAK 读取工具。

格式（本项目实测，Switch 版 re_chunk_000.pak + patch_XXX）：
    文件头 12 字节: magic "KPKA" | u32 version=4 | u32 条目数
    条目表 每条 48 字节:
        +0x00 u32 hash_a
        +0x04 u32 hash_b
        +0x08 u32 hash_c
        +0x0C u64 数据偏移
        +0x14 u32 压缩后大小
        +0x18 u32 0
        +0x1C u32 解压后大小
        +0x20 u32 0
        +0x24 u32 标志(2 = zstd 压缩)
        +0x28 u32 0
        +0x2C u32 hash_d
    数据体: zstd 帧（用 zstandard 解压）
    pak 里没有文件名，只有 hash；文件名要靠 "文件内容里内嵌的 UTF-16LE 路径" 或社区 hash 表倒推。

常用：
    python 06_tools/mhrs_pak.py info   <pak>
    python 06_tools/mhrs_pak.py list   <pak> --limit 40 [--needle 字符串]
    python 06_tools/mhrs_pak.py extract <pak> --idx 5520 --out .cache/x
    python 06_tools/mhrs_pak.py find   <pak> --needle player/Fsm/LongSword   [--utf16]
    python 06_tools/mhrs_pak.py dump   <pak> --idx 5520 --strings
"""
import argparse
import json
import os
import re
import struct
import sys

try:
    import zstandard as zstd
except ImportError:
    sys.exit("需要 zstandard:  pip install zstandard")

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


def cmd_info(pak):
    print(f"{pak.path}  version={pak.version}  entries={pak.count}  size={pak.size:,}")
    print("（每条只解压前若干字节，个别大文件统计不到；精确统计要全量解压）")
    magics = {}
    for i in range(pak.count):
        d = pak.read(i, 4096)
        if d:
            m = d[:4]
            magics[m] = magics.get(m, 0) + 1
    print("magic 统计（前 25）：")
    for m, c in sorted(magics.items(), key=lambda x: -x[1])[:25]:
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in m)
        print(f"  {m.hex()}  {asc:<6} {c}")


def cmd_list(pak, limit, needle):
    n = 0
    for i in range(pak.count):
        d = pak.read(i, 16384)
        if not d:
            continue
        if needle:
            pat = needle.encode("utf-16-le") if needle.isascii() else needle.encode()
            if pat not in d:
                continue
        print(f"{i:6d}  {d[:4].hex()}  us={pak.entries[i]['usize']:>9}  " +
              "".join(chr(b) if 32 <= b < 127 else "." for b in d[:24]))
        n += 1
        if limit and n >= limit:
            break
    print(f"-- 共 {n} 条")


def cmd_extract(pak, idx, outdir):
    data = pak.data(idx)
    os.makedirs(outdir, exist_ok=True)
    name = f"{os.path.basename(pak.path)}.{idx:05d}.{data[:4].hex()}.bin"
    p = os.path.join(outdir, name)
    open(p, "wb").write(data)
    print(f"{p}  ({len(data):,} 字节)")


def cmd_find(pak, needle, utf16, limit):
    pats = []
    if utf16 or needle.isascii():
        pats.append(needle.encode("utf-16-le"))
    pats.append(needle.encode("utf-8"))
    hits = 0
    for i in range(pak.count):
        try:
            d = pak.data(i)
        except Exception:
            continue
        if any(p in d for p in pats):
            print(f"idx {i:6d}  magic={d[:4].hex()}  us={len(d):>9}")
            hits += 1
            if limit and hits >= limit:
                break
    print(f"-- 命中 {hits}")


def cmd_dump(pak, idx, strings):
    d = pak.data(idx)
    print(f"idx={idx} len={len(d):,} magic={d[:4].hex()}")
    print(d[:96].hex(" "))
    if strings:
        S = re.compile(rb"[ -~]{4,}")
        A16 = re.compile(rb"(?:[ -~]\x00){4,}")
        a = [m.group().decode() for m in S.finditer(d)]
        u = [m.group().decode("utf-16-le", "ignore") for m in A16.finditer(d)]
        print(f"-- ascii {len(a)}: {a[:40]}")
        print(f"-- utf16 {len(u)}: {u[:40]}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["info", "list", "extract", "find", "dump"])
    ap.add_argument("pak")
    ap.add_argument("--idx", type=int)
    ap.add_argument("--out", default=".cache/mhrs")
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--needle", default="")
    ap.add_argument("--utf16", action="store_true")
    ap.add_argument("--strings", action="store_true")
    a = ap.parse_args()

    pak = Pak(a.pak)
    if a.cmd == "info":
        cmd_info(pak)
    elif a.cmd == "list":
        cmd_list(pak, a.limit, a.needle)
    elif a.cmd == "extract":
        cmd_extract(pak, a.idx, a.out)
    elif a.cmd == "find":
        cmd_find(pak, a.needle, True, a.limit)
    elif a.cmd == "dump":
        cmd_dump(pak, a.idx, a.strings)


if __name__ == "__main__":
    main()
