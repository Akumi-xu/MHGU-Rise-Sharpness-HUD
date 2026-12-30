import struct


HDR = 0x0C


ENT = 0x50


NAME = 0x40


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
