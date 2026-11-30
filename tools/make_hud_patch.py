#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成"隐藏原生斩味条"的 HUD 布局补丁。

原理
----
任务内 HUD 的布局在 `<语言>/arc/quest_<语言>.arc` 里的 `eng\\GUI\\01_quest\\hud\\hud0`。
这个布局里有一组按名字引用的节点：

    sharp, sharp_0 … sharp_6, sharp_0a … sharp_6a

游戏脚本按名字查这些节点来画斩味条。把名字等长改成 `xharq*` 之后，脚本查不到，
斩味条就不会被驱动 —— 不是"盖住"，是根本没人画它。

等长替换意味着文件大小、所有偏移都不变，只动字符串表，风险最低。

用法
----
    python make_hud_patch.py <源 quest_xx.arc> <输出.arc>

源包建议用高清材质包里的那份（chS/arc/quest_chS.arc），这样补丁包里
同时保留高清 HUD 贴图；用游戏原版那份也能用，只是 HUD 贴图回到原版。
"""

import os
import re
import struct
import sys
import zlib

HDR = 0x0C
ENT = 0x50
NAME = 0x40
TARGET = 'hud\\hud0'


def parse(path):
    d = open(path, 'rb').read()
    if d[:4] != b'ARC\0':
        raise SystemExit('不是 ARC 文件: %r' % d[:4])
    ver, cnt = struct.unpack_from('<HH', d, 4)
    out = []
    for i in range(cnt):
        off = HDR + i * ENT
        name = d[off:off + NAME].split(b'\0')[0].decode('utf-8', 'replace')
        h, csize, sz, foff = struct.unpack_from('<4I', d, off + NAME)
        out.append({'name': name, 'hash': h, 'csize': csize,
                    'dsize': sz & 0x3FFFFFFF, 'flags': sz & 0xC0000000,
                    'blob': d[foff:foff + csize]})
    return ver, out


def write(path, ver, entries):
    cnt = len(entries)
    start = (HDR + cnt * ENT + 0xFF) & ~0xFF
    out = bytearray(start)
    struct.pack_into('<4sHHI', out, 0, b'ARC\0', ver, cnt, 0)
    off = start
    body = bytearray()
    for i, e in enumerate(entries):
        base = HDR + i * ENT
        out[base:base + NAME] = e['name'].encode('utf-8').ljust(NAME, b'\0')
        struct.pack_into('<4I', out, base + NAME, e['hash'], len(e['blob']),
                         e['dsize'] | e['flags'], off)
        body += e['blob']
        off += len(e['blob'])
    open(path, 'wb').write(bytes(out) + bytes(body))
    return len(out) + len(body)


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 1
    src, dst = argv[1], argv[2]
    ver, entries = parse(src)

    hit = None
    for e in entries:
        if e['name'].endswith(TARGET):
            hit = e
    if not hit:
        print('找不到条目:', TARGET)
        return 1

    data = zlib.decompress(hit['blob'])
    patched = re.sub(rb'sharp(_[0-6]a?)?\x00',
                     lambda m: b'xharq' + (m.group(1) or b'') + b'\x00', data)
    if len(patched) != len(data):
        print('长度变了，放弃')
        return 1
    print('hud0: %d 字节，改名 %d 处' % (len(patched), patched.count(b'xharq')))

    hit['blob'] = zlib.compress(patched, 9)
    hit['dsize'] = len(patched)

    n = write(dst, ver, entries)
    print('写出 %s（%d 字节）' % (dst, n))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
