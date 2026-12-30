"""Read the sharpness HUD inputs from a local Switch Rise/Sunbreak dump."""

from io import BytesIO
import struct

import numpy as np
from PIL import Image

from mhrs_pak import Pak

MASK32 = 0xFFFFFFFF


def hash_path(path):
    data = path.encode("utf-16le")
    value = MASK32
    for offset in range(0, len(data), 4):
        block = data[offset:offset + 4]
        word = (int.from_bytes(block, "little") * 0xCC9E2D51) & MASK32
        word = (word << 15 | word >> 17) & MASK32
        value ^= (word * 0x1B873593) & MASK32
        if len(block) == 4:
            value = ((value << 13 | value >> 19) * 5 + 0xE6546B64) & MASK32
    value ^= len(data)
    value = ((value ^ (value >> 16)) * 0x85EBCA6B) & MASK32
    value = ((value ^ (value >> 13)) * 0xC2B2AE35) & MASK32
    return value ^ (value >> 16)


def read_dump(dump, paths):
    names = {f"natives/nsw/{path}": path for path in paths}
    keys = {(hash_path(name.lower()), hash_path(name.upper())): path
            for name, path in names.items()}
    result = {}
    for file in sorted(dump.glob("re_chunk_000.pak*"), reverse=True):
        pak = Pak(file)
        try:
            for entry in pak.entries:
                path = keys.pop(entry["hashes"][1:3], None)
                if path is None:
                    continue
                if entry["flags"] == 0:
                    pak.f.seek(entry["off"])
                    data = pak.f.read(entry["csize"])
                else:
                    data = pak.data(entry["idx"])
                if len(data) != entry["usize"]:
                    raise ValueError(f"Incomplete Rise resource {path}")
                result[path] = data
                print(f"{file.name} #{entry['idx']} {path}")
        finally:
            pak.f.close()
        if not keys:
            return result
    raise FileNotFoundError(f"References missing from {dump}\n" + "\n".join(keys.values()))


def decode_rise_texture(data):
    magic, version, width, height, depth, counts, fmt, layout = struct.unpack_from(
        "<4sI4HII", data
    )
    if ((magic, version, depth, counts & 0xFFF, fmt, layout)
            != (b"TEX\0", 28, 1, 1, 0x63, 1) or not width or not height):
        raise ValueError("Unexpected Rise HUD atlas encoding")
    offset, stored, padded = struct.unpack_from("<QII", data, 40)
    if not 0 < stored <= padded or offset + stored > len(data):
        raise ValueError("Invalid Switch HUD mip")
    # The archive omits a zero-filled tail from the block-linear mip.
    raw = np.zeros(padded, dtype=np.uint8)
    raw[:stored] = np.frombuffer(data, np.uint8, stored, offset)
    super_width = 1 << data[33]
    super_height = 1 << (data[32] & 15)
    blocks_x, blocks_y = (width + 3) // 4, (height + 3) // 4
    y, x = np.indices((blocks_y, blocks_x))
    stride = 4 * super_width
    columns = (blocks_x + stride - 1) // stride
    region = y // (8 * super_height) * columns + x // stride
    gob = (region * super_width * super_height
           + (x // 4 % super_width) * super_height + y // 8 % super_height)
    within = ((x & 2) << 3) | ((x & 1) << 1) | ((y & 6) << 1) | (y & 1)
    addresses = (gob * 32 + within) * 16
    if addresses.max() + 16 > padded:
        raise ValueError("Switch HUD texture blocks outside the mip")
    blocks = raw[addresses[..., None] + np.arange(16)].tobytes()
    # Decode as BC7 UNORM to preserve the packed sRGB sample values.
    header = struct.pack("<7I11I", 124, 0x81007, height, width, len(blocks), 0, 1, *(0,) * 11)
    pixel = struct.pack("<II4s5I", 32, 4, b"DX10", *(0,) * 5)
    caps = struct.pack("<5I", 0x1000, 0, 0, 0, 0)
    dx10 = struct.pack("<5I", 0x62, 3, 0, 1, 0)
    with Image.open(BytesIO(b"DDS " + header + pixel + caps + dx10 + blocks)) as image:
        return image.convert("RGBA")
