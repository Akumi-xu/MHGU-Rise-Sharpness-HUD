"""MHGU (MT Framework v160) .tex 编码器 / 解码器

本文件实现 PNG -> MHGU 可用 .tex 的完整编码路径，同时自带解码路径用于 round-trip 自验证，
不依赖 tool/SoupTextures 的任何文件，也不依赖 texconv.exe。

================================================================================
一、.tex 文件结构（基于实测样本 + Silvris 的 Noesis 插件 tex_mtFramework_tex.py）
================================================================================

整文件小端（LE）。实测样本 magic 字节恒为 54 45 58 00 = "TEX\\0"。

偏移  类型   字段说明
----  ----   ---------------------------------------------------------------
0x00  u32    magic = 0x00584554（字节 "TEX\\0"）
0x04  u32    位域：version[11:0] | unk1[23:12] | unused[27:24] | alphaFlags[31:28]
0x08  u32    位域：mipCount[5:0] | width[18:6] | height[31:19]
0x0C  u32    位域：unk2[7:0] | format[15:8] | unk3[31:16]
0x10  u32    overall：所有 mip 像素数据的总字节数
0x14  u32×N  N = mipCount，各 mip 相对偏移（相对"偏移表之后"的起点，mip0 恒为 0）
0x14+4N      像素数据起点：mip0、mip1 …… 依次紧排，每段大小见下

实测常量（73 个样本 100% 一致）：
  version=160, unk1=8, unused=0, alphaFlags=2, unk2=1, unk3=1

format 枚举（Noesis 插件 v160 分支，已与实测字节逐一核对）：
  0x07 = RGBA8/BGRA8888  block 1x1, 4 字节/块
  0x13 = DXT1 / BC1      block 4x4, 8 字节/块
  0x17 = DXT5 / BC3      block 4x4, 16 字节/块
  0x19 = ATI1 / BC4      block 4x4, 8 字节/块（单通道）
  0x1F = ATI2 / BC5      block 4x4, 16 字节/块（双通道）

实测样本中 *_BM.tex = 0x17(DXT5)、*_BM+A.tex = 0x19(ATI1)、common 里的 =
0x13(DXT1)，没有出现 0x07/0x1F。

================================================================================
二、像素数据布局：Nintendo Switch (Tegra) block-linear / GOB swizzle
================================================================================

不是线性排布。Noesis 插件对 v160 的数据一律调用
`rapi.callExtensionMethod("untile_blocklineargob", data, wBlocks, hBlocks, blockSize, blockHeight)`，
即 Tegra 的 GOB（group of blocks）block-linear 布局。本文件按其定义独立实现，
GOB 内的位序用真实样本反推（详见 GOB_PATTERNS 处的注释）：

  * 一个 GOB = 64 字节宽 × 8 个"块行"
        gob_w_blocks = 64 // bytes_per_block
        gob_h_blocks = 8
    （DXT1/ATI1: 8×8 块 = 32×32 像素；DXT5/ATI2: 4×8 块 = 16×32 像素；
      RGBA8: 16×8 块 = 16×8 像素）
  * GOB 内部的块顺序 **不是行主序**，而是实测出来的位序（见 GOB_PATTERNS）：
        16 字节/块 -> "rcrrc"    （与 Aclios swizzler 逐字节一致）
         8 字节/块 -> "crcrrc"    （本项目用 seam 判据在真实样本上选出）
    'r'/'c' 表示文件内 GOB 局部块序号的第 i 位取自行的第几位 / 列的第几位。
  * GOB 之间按 swizzle 指数 k 排列：先把 GOB 竖切成 2^k 个一组的 "super-block"，
    super-block 之间行主序，super-block 内先走 GOB 列、再走组内 GOB 行：
        gob_seq = (gy >> k) * (gobs_per_row << k) + gx * (1 << k) + (gy & ((1 << k) - 1))
  * k 由 mip 高度决定，★ 2026-11-06 修正为 **有上限 4**（原公式漏了 min）：
        gobs_per_col = padded_blocks_y / 8      # padded 见下
        k = min(log2(gobs_per_col), 4)          # requires 2 的幂；★ 上限 4
    512 及以下 log2 结果本就 ≤4，所以历史上一直"看着正常"；
    1024 → log2=5、2048 → 6，不封顶就超限 ⇒ 进游戏整张碎成拼图/条纹。
    完整推导与验证法见 skill 的 `references\tex-swizzle.md`。

  * 每个 mip 的块网格会先补齐到整数个 GOB（至少 1×1 个 GOB）：
        padded_bx = align_up(ceil(w/blockW), gob_w_blocks)
        padded_by = align_up(ceil(h/blockH), gob_h_blocks)
    该 mip 的段大小 = padded_bx * padded_by * bytes_per_block，这也是实测结果：
      128x128 DXT5 mip0 = 32*32*16 = 16384 ✓
       16x16 DXT5 mip3 = 4*8*16   = 512   （块网格 4x4 被补齐到 4x8）✓
       16x16 DXT1 mip2 = 8*8*8    = 512   （块网格 4x4 被补齐到 8x8）✓
    因此"每个 mip 段 >= 512 字节"是补齐的自然结果，不是独立规则。

  实测锚点（orig001full 下的 m_helm001_BM.tex，128x128 DXT5，8 层 mip）：
    头部 52 字节；mip 偏移 = [0,16384,20480,21504,22016,22528,23040,23552]
    段大小 = [16384,4096,1024,512,512,512,512,512]，总和 24064 = 头部里的 overall，
    且 52 + 24064 = 24116 = 文件大小（无文件尾多余数据）。

================================================================================
三、用法
================================================================================

命令行：
    python texwrite.py info    <in.tex>
    python texwrite.py decode  <in.tex>  <out.png>
    python texwrite.py encode  <in.png>  <out.tex> [--fmt DXT5] [--mips N]
    python texwrite.py encode-like <template.tex> <in.png> <out.tex>   # 沿用模板格式/尺寸

Python：
    import texwrite
    info = texwrite.parse_tex(open("a.tex","rb").read())
    img  = texwrite.decode_tex(info)                 # -> PIL.Image (RGBA)
    data = texwrite.encode_tex(img, fmt="DXT5")      # -> bytes
    data = texwrite.encode_like(open("t.tex","rb").read(), img)   # 与模板同格式同尺寸
"""
from __future__ import annotations

import argparse
import math
import struct
import sys
from dataclasses import dataclass, field
from typing import Optional

import numpy as np
from PIL import Image

# Windows 控制台默认 GBK：脚本会打印 ✔/✓/⚠ 等符号，不防一手会 UnicodeEncodeError
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

# ============================================================================
# 常量
# ============================================================================

MAGIC = 0x00584554          # 字节 "TEX\0"
VERSION_MHGU = 160

# 实测恒定的头部常量（73 个样本完全一致）
CONST_UNK1 = 0x008
CONST_UNUSED = 0x0
CONST_ALPHA_FLAGS = 0x2
CONST_UNK2 = 0x01
CONST_UNK3 = 0x0001

TEX_MIN_MIP_BYTES = 512     # 一个 GOB 的字节数；仅用于文档说明，实际由 GOB 补齐决定

# 格式表：id -> (名字, 块宽像素, 块高像素, 字节/块, 编码器)
FORMATS = {
    0x07: ("RGBA8", 1, 1, 4),
    0x13: ("DXT1", 4, 4, 8),
    0x17: ("DXT5", 4, 4, 16),
    0x19: ("ATI1", 4, 4, 8),
    0x1F: ("ATI2", 4, 4, 16),
}
NAME_TO_ID = {v[0]: k for k, v in FORMATS.items()}


def _die(msg: str) -> None:
    raise ValueError(msg)


# ============================================================================
# Tegra block-linear（GOB swizzle）
# ============================================================================

def gob_dims(bytes_per_block: int) -> tuple[int, int]:
    """返回一个 GOB 覆盖的块数 (宽, 高)。"""
    if 64 % bytes_per_block:
        _die("bytes_per_block=%d 无法整除 64，GOB 宽度无定义" % bytes_per_block)
    return 64 // bytes_per_block, 8


# ---------------------------------------------------------------------------
# GOB 内部的块排列位序（本项目的关键实测结论）
#
# 字符串第 i 个字符说明「文件内 GOB 局部块序号」的第 i 位取自行的第几位还是列的第几位：
#   'r' = 取 iny 的下一个高位，'c' = 取 inx 的下一个高位。
# 即位序从低位到高位排列。注意这【不是】行主序。
#
#   16 字节/块（DXT5/ATI2，GOB = 4 块宽 x 8 块高）："rcrrc"
#       与 SoupTextures 的 Aclios swizzler 输出逐字节一致（128x128 DXT5 实测）
#    8 字节/块（DXT1/ATI1，GOB = 8 块宽 x 8 块高）："crcrrc"
#       由 seam 判据在 4 个真实样本上选出，显著优于其他 19 种组合
#    4 字节/块（RGBA8，GOB = 16 块宽 x 8 块高）："ccrcrrc"
#       外推（无样本），标注为未实测
# ---------------------------------------------------------------------------
GOB_PATTERNS = {16: "rcrrc", 8: "crcrrc", 4: "ccrcrrc"}


def gob_pattern(bytes_per_block: int) -> str:
    p = GOB_PATTERNS.get(bytes_per_block)
    if p is None:
        _die("没有 %d 字节/块 的 GOB 位序实测值，无法确定布局" % bytes_per_block)
    gw, gh = gob_dims(bytes_per_block)
    n_r = sum(1 for ch in p if ch == "r")
    n_c = sum(1 for ch in p if ch == "c")
    if n_r != gh.bit_length() - 1 or n_c != gw.bit_length() - 1:
        _die("GOB 位序表 %r 与 GOB 尺寸 %dx%d 不匹配" % (p, gw, gh))
    return p


def _gob_local_index(pattern: str, iny: np.ndarray, inx: np.ndarray) -> np.ndarray:
    """按位序 pattern 把 GOB 内坐标 (iny, inx) 映射成文件中的 GOB 局部块序号。"""
    local = np.zeros_like(iny)
    ri = ci = 0
    for pos, ch in enumerate(pattern):
        if ch == "r":
            local |= ((iny >> ri) & 1) << pos
            ri += 1
        else:
            local |= ((inx >> ci) & 1) << pos
            ci += 1
    return local


def padded_block_dims(w: int, h: int, bw: int, bh: int, bpb: int) -> tuple[int, int]:
    """把块网格补齐到整数个 GOB，返回补齐后的 (块列数, 块行数)。"""
    gw, gh = gob_dims(bpb)
    bx = (w + bw - 1) // bw
    by = (h + bh - 1) // bh
    bx = max(1, (bx + gw - 1) // gw * gw)
    by = max(1, (by + gh - 1) // gh * gh)
    return bx, by


def swizzle_k_for(padded_blocks_y: int) -> int:
    """由补齐后的块行数推导 swizzle 指数 k（super-block 内 GOB 行数 = 2**k）。

    ★ 2026-11-06 修正：**k 有上限 4**，不是"一个 super-block 铺满整高"。
       k = min(log2(每列 GOB 数), 4)

    实测锚点（原版 romfs 样本 + mip 链自洽反推）：
      128 高 DXT5 → k=2；256 → 3；512 → 4；**1024 → 仍是 4**；**2048 → 仍是 4**
    旧实现直接用 log2（不封顶）：512 及以下恰好 ≤4 所以一直"正常"，
    1024 算出 5、2048 算出 6 ⇒ 进游戏整张碎成拼图/条纹（历史"512 上限"的真因）。
    判据不能靠"解码→编码逐字节一致"（同一 k 两边抵消）。

    推导与验证见 skill 的 `references\tex-swizzle.md`；独立参考实现 `mtgu_tex.py`。
    """
    gobs_per_col = padded_blocks_y // 8
    if gobs_per_col < 1:
        gobs_per_col = 1
    k = gobs_per_col.bit_length() - 1
    if (1 << k) != gobs_per_col:
        _die("GOB 行数 %d 不是 2 的幂：无法确定 swizzle 指数（高度 %d 像素不合规）"
             % (gobs_per_col, padded_blocks_y * 4))
    return min(k, 4)


def _gob_index_table(padded_bx: int, padded_by: int, bpb: int, k: int) -> np.ndarray:
    """返回形状 (padded_by, padded_bx) 的整数数组：每个逻辑块在 swizzled 流中的块序号。

    即 out[by, bx] = 该块在文件里的第几个块。
    """
    gw, gh = gob_dims(bpb)
    pattern = gob_pattern(bpb)
    gx_n = padded_bx // gw
    gy_n = padded_by // gh
    if padded_bx % gw or padded_by % gh:
        _die("块网格 (%d,%d) 未补齐到 GOB(%d,%d)" % (padded_bx, padded_by, gw, gh))
    if (1 << k) > gy_n or gy_n % (1 << k):
        _die("swizzle k=%d 与 GOB 行数 %d 不匹配" % (k, gy_n))

    bx = np.arange(padded_bx, dtype=np.int64)[None, :].repeat(padded_by, 0)
    by = np.arange(padded_by, dtype=np.int64)[:, None].repeat(padded_bx, 1)
    gx = bx // gw
    gy = by // gh
    inx = bx % gw
    iny = by % gh
    # GOB 之间的顺序：super-block 行主序，super-block 内列优先
    gob_seq = (gy >> k) * (gx_n << k) + gx * (1 << k) + (gy & ((1 << k) - 1))
    idx = gob_seq * (gw * gh) + _gob_local_index(pattern, iny, inx)
    n = padded_bx * padded_by
    if idx.max() >= n or idx.min() < 0:
        _die("GOB 索引越界（max=%d, n=%d）" % (idx.max(), n))
    return idx


def deswizzle_mip(raw: bytes, w: int, h: int, bw: int, bh: int, bpb: int,
                  k: Optional[int] = None) -> np.ndarray:
    """把一个 mip 的原始字节反混淆成 (块行, 块列, bpb) 的 uint8 数组。

    只返回纹理实际覆盖的块（尺寸 = ceil(w/bw) × ceil(h/bh)），
    忽略补齐出来的 padding 块。
    """
    pbx, pby = padded_block_dims(w, h, bw, bh, bpb)
    need = pbx * pby * bpb
    if len(raw) < need:
        _die("mip 数据不足：需要 %d 字节（补齐后 %d×%d 块），实际只有 %d"
             % (need, pbx, pby, len(raw)))
    if k is None:
        k = swizzle_k_for(pby)
    idx = _gob_index_table(pbx, pby, bpb, k)
    src = np.frombuffer(raw[:need], dtype=np.uint8).reshape(pbx * pby, bpb)
    out = src[idx.reshape(-1)].reshape(pby, pbx, bpb)
    bx = (w + bw - 1) // bw
    by = (h + bh - 1) // bh
    return out[:by, :bx, :]


def swizzle_mip(blocks: np.ndarray, w: int, h: int, bw: int, bh: int, bpb: int,
                k: Optional[int] = None) -> bytes:
    """deswizzle_mip 的逆：把 (块行, 块列, bpb) 的块数组写成 swizzled 字节流。

    输出长度 = 补齐后块数 × bpb（即该 mip 在文件里的段大小）。
    """
    pbx, pby = padded_block_dims(w, h, bw, bh, bpb)
    if k is None:
        k = swizzle_k_for(pby)
    buf = np.zeros((pby, pbx, bpb), dtype=np.uint8)
    if blocks.dtype != np.uint8:
        blocks = blocks.astype(np.uint8)
    buf[:blocks.shape[0], :blocks.shape[1], :] = blocks
    idx = _gob_index_table(pbx, pby, bpb, k)
    out = np.empty((pbx * pby, bpb), dtype=np.uint8)
    out[idx.reshape(-1)] = buf.reshape(pbx * pby, bpb)
    return out.tobytes()


# ============================================================================
# 块压缩格式解码（向量化，块内 16 像素用循环）
# ============================================================================

def _rgb565_to_rgb(c: np.ndarray) -> np.ndarray:
    """(n,) uint16 RGB565 -> (n,3) int32 RGB888（位复制扩展）。"""
    r = (c >> 11) & 0x1F
    g = (c >> 5) & 0x3F
    b = c & 0x1F
    r = (r << 3) | (r >> 2)
    g = (g << 2) | (g >> 4)
    b = (b << 3) | (b >> 2)
    return np.stack([r, g, b], axis=1).astype(np.int32)


def _unpack_colour_index(bits: np.ndarray, n: int) -> np.ndarray:
    """从 32 位索引字取出 16 个 2 位索引，返回 (n,16)。"""
    idx = np.zeros((n, 16), dtype=np.uint8)
    for p in range(16):
        idx[:, p] = (bits >> (2 * p)) & 3
    return idx


def _bc1_colour_blocks(blocks: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """把 (n,8) 的 BC1 块解成 (n,16,4) RGBA（含 3 色模式的 1-bit alpha）。"""
    n = blocks.shape[0]
    c0 = blocks[:, 0].astype(np.uint32) | (blocks[:, 1].astype(np.uint32) << 8)
    c1 = blocks[:, 2].astype(np.uint32) | (blocks[:, 3].astype(np.uint32) << 8)
    p0 = _rgb565_to_rgb(c0)
    p1 = _rgb565_to_rgb(c1)
    gt = c0 > c1

    pal = np.zeros((n, 4, 3), dtype=np.int32)
    pal[:, 0] = p0
    pal[:, 1] = p1
    pal[:, 2] = np.where(gt[:, None], (2 * p0 + p1 + 1) // 3, (p0 + p1) // 2)
    pal[:, 3] = np.where(gt[:, None], (p0 + 2 * p1 + 1) // 3, 0)

    bits = (blocks[:, 4].astype(np.uint32) | (blocks[:, 5].astype(np.uint32) << 8)
            | (blocks[:, 6].astype(np.uint32) << 16) | (blocks[:, 7].astype(np.uint32) << 24))
    idx = _unpack_colour_index(bits, n)

    rgba = np.zeros((n, 16, 4), dtype=np.uint8)
    rgba[:, :, :3] = pal[np.arange(n)[:, None], idx].astype(np.uint8)
    transparent = (~gt)[:, None] & (idx == 3)
    rgba[:, :, 3] = np.where(transparent, 0, 255)
    return rgba


def _bc4_channel_blocks(blocks: np.ndarray) -> np.ndarray:
    """(n,8) BC4 块 -> (n,16) 单通道值。"""
    n = blocks.shape[0]
    a0 = blocks[:, 0].astype(np.int32)
    a1 = blocks[:, 1].astype(np.int32)
    bits = np.zeros(n, dtype=np.int64)
    for i in range(6):
        bits |= blocks[:, 2 + i].astype(np.int64) << (8 * i)
    idx8 = np.zeros((n, 16), dtype=np.int32)
    for p in range(16):
        idx8[:, p] = (bits >> (3 * p)) & 7

    gt = a0 > a1
    pal = np.zeros((n, 8), dtype=np.int32)
    pal[:, 0] = a0
    pal[:, 1] = a1
    for i in range(2, 8):
        v8 = ((8 - i) * a0 + (i - 1) * a1 + 3) // 7
        if i <= 5:
            v6 = ((6 - i) * a0 + (i - 1) * a1 + 2) // 5
        else:
            v6 = np.full(n, 0 if i == 6 else 255, dtype=np.int32)
        pal[:, i] = np.where(gt, v8, v6)
    return pal[np.arange(n)[:, None], idx8].astype(np.uint8)


def _finish(a: np.ndarray, w: int, h: int) -> np.ndarray:
    """(by, bx, bh, bw, 4) -> (h, w, 4)，块内按行优先展开，右下裁掉 padding。"""
    by_n, bx_n, bh, bw, ch = a.shape
    img = a.transpose(0, 2, 1, 3, 4).reshape(by_n * bh, bx_n * bw, ch)
    return img[:h, :w]


def decode_blocks(blocks: np.ndarray, fmt_id: int, w: int, h: int) -> np.ndarray:
    """把一个 mip 的块数组解码成 (h,w,4) RGBA。

    blocks: (块行, 块列, 字节/块) uint8，由 deswizzle_mip 产生。
    """
    name, bw, bh, bpb = FORMATS[fmt_id]
    by_n, bx_n = blocks.shape[0], blocks.shape[1]
    n = by_n * bx_n
    flat = blocks.reshape(n, bpb)

    if name == "RGBA8":
        # 实测样本没有 0x07，此处按 Noesis 的 "b8g8r8a8" 实现（未实测验证）
        return flat.reshape(by_n, bx_n, 4)[:, :, [2, 1, 0, 3]][:h, :w]

    if name == "DXT1":
        v = _bc1_colour_blocks(flat)                    # (n,16,4)
    elif name == "DXT5":
        v = _bc1_colour_blocks(flat[:, 8:16])
        v[:, :, 3] = _bc4_channel_blocks(flat[:, 0:8])
    elif name == "ATI1":
        r = _bc4_channel_blocks(flat)                   # (n,16)
        v = np.empty((n, 16, 4), dtype=np.uint8)
        v[:, :, 0] = v[:, :, 1] = v[:, :, 2] = r
        v[:, :, 3] = 255
    elif name == "ATI2":
        v = np.empty((n, 16, 4), dtype=np.uint8)
        v[:, :, 0] = _bc4_channel_blocks(flat[:, 0:8])
        v[:, :, 1] = _bc4_channel_blocks(flat[:, 8:16])
        v[:, :, 2] = 0
        v[:, :, 3] = 255
    else:
        _die("未知格式 %r" % fmt_id)

    return _finish(v.reshape(by_n, bx_n, 16, 4).reshape(by_n, bx_n, bh, bw, 4), w, h)


# ============================================================================
# 块压缩格式编码
# ============================================================================

def _rgb_to_rgb565(px: np.ndarray) -> np.ndarray:
    """(n,3) int32 RGB888 -> (n,) uint16 RGB565（各通道独立四舍五入，不会互相进位）。"""
    r = px[:, 0].astype(np.int32)
    g = px[:, 1].astype(np.int32)
    b = px[:, 2].astype(np.int32)
    r5 = np.clip((r * 31 + 127) // 255, 0, 31)
    g6 = np.clip((g * 63 + 127) // 255, 0, 63)
    b5 = np.clip((b * 31 + 127) // 255, 0, 31)
    return ((r5 << 11) | (g6 << 5) | b5).astype(np.uint16)


def _blockify(rgba: np.ndarray, bw: int, bh: int) -> tuple[np.ndarray, int, int]:
    """(h,w,4) -> (n, bw*bh, 4) 块数组，右下不足处补 0；并返回块网格尺寸。"""
    h, w = rgba.shape[:2]
    bx_n = (w + bw - 1) // bw
    by_n = (h + bh - 1) // bh
    pad = np.zeros((by_n * bh, bx_n * bw, 4), dtype=np.uint8)
    pad[:h, :w] = rgba
    a = pad.reshape(by_n, bh, bx_n, bw, 4).transpose(0, 2, 1, 3, 4)
    return a.reshape(by_n * bx_n, bh * bw, 4), bx_n, by_n


def _pick_colour_endpoints(px: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(n,P,3) 像素 -> 每块一对端点颜色 (n,3)。

    用 PCA 主方向投影后取两端像素，比单纯 min/max 更贴合块内颜色分布。
    """
    n, p, _ = px.shape
    f = px.astype(np.float32)
    mean = f.mean(axis=1, keepdims=True)
    d = f - mean
    cov = np.einsum("npi,npj->nij", d, d) / p
    # 批量对称矩阵特征分解
    _, vecs = np.linalg.eigh(cov)
    dirv = vecs[:, :, 2]                                   # 最大特征值对应的方向
    t = np.einsum("npi,ni->np", d, dirv)
    lo = px[np.arange(n), np.argmin(t, axis=1)]
    hi = px[np.arange(n), np.argmax(t, axis=1)]
    return lo, hi


def encode_bc1(rgba_blocks: np.ndarray) -> np.ndarray:
    """(n,16,4) RGBA 块 -> BC1 (n,8) uint8。始终用 4 色模式（c0 >= c1）。"""
    n = rgba_blocks.shape[0]
    px = rgba_blocks[:, :, :3].astype(np.int32)
    lo, hi = _pick_colour_endpoints(px)
    c_lo = _rgb_to_rgb565(lo)
    c_hi = _rgb_to_rgb565(hi)

    swap = c_lo > c_hi
    c0 = np.where(swap, c_lo, c_hi).astype(np.uint32)
    c1 = np.where(swap, c_hi, c_lo).astype(np.uint32)

    p0 = _rgb565_to_rgb(c0)
    p1 = _rgb565_to_rgb(c1)
    gt = (c0 > c1)[:, None]
    pal = np.zeros((n, 4, 3), dtype=np.int32)
    pal[:, 0] = p0
    pal[:, 1] = p1
    pal[:, 2] = np.where(gt, (2 * p0 + p1 + 1) // 3, (p0 + p1) // 2)
    pal[:, 3] = np.where(gt, (p0 + 2 * p1 + 1) // 3, 0)

    dist = ((px[:, :, None, :] - pal[:, None, :, :]) ** 2).sum(axis=-1)
    idx = dist.argmin(axis=-1).astype(np.uint32)           # (n,16)

    bits = np.zeros(n, dtype=np.uint32)
    for p in range(16):
        bits |= idx[:, p] << (2 * p)

    out = np.empty((n, 8), dtype=np.uint8)
    out[:, 0] = c0 & 0xFF
    out[:, 1] = (c0 >> 8) & 0xFF
    out[:, 2] = c1 & 0xFF
    out[:, 3] = (c1 >> 8) & 0xFF
    out[:, 4] = bits & 0xFF
    out[:, 5] = (bits >> 8) & 0xFF
    out[:, 6] = (bits >> 16) & 0xFF
    out[:, 7] = (bits >> 24) & 0xFF
    return out


def encode_bc4_channel(vals: np.ndarray) -> np.ndarray:
    """(n,16) uint8 单通道值 -> BC4 (n,8) uint8（尽量用 8 值模式）。"""
    n = vals.shape[0]
    v = vals.astype(np.int32)
    a0 = v.max(axis=1)
    a1 = v.min(axis=1)
    pal = np.zeros((n, 8), dtype=np.int32)
    pal[:, 0] = a0
    pal[:, 1] = a1
    gt = a0 > a1
    for i in range(2, 8):
        g8 = ((8 - i) * a0 + (i - 1) * a1 + 3) // 7
        if i <= 5:
            g6 = ((6 - i) * a0 + (i - 1) * a1 + 2) // 5
        else:
            g6 = np.full(n, 0 if i == 6 else 255, dtype=np.int32)
        pal[:, i] = np.where(gt, g8, g6)

    dist = np.abs(v[:, :, None] - pal[:, None, :])
    idx = dist.argmin(axis=-1).astype(np.int64)            # (n,16)

    bits = np.zeros(n, dtype=np.int64)
    for p in range(16):
        bits |= idx[:, p] << (3 * p)

    out = np.empty((n, 8), dtype=np.uint8)
    out[:, 0] = a0.astype(np.uint8)
    out[:, 1] = a1.astype(np.uint8)
    for i in range(6):
        out[:, 2 + i] = (bits >> (8 * i)) & 0xFF
    return out


def encode_blocks(rgba: np.ndarray, fmt_id: int) -> np.ndarray:
    """(h,w,4) RGBA -> (by, bx, bpb) 块数组（该格式的原始块字节）。"""
    name, bw, bh, bpb = FORMATS[fmt_id]
    blocks, bx_n, by_n = _blockify(rgba, bw, bh)
    n = blocks.shape[0]
    if name == "DXT1":
        flat = encode_bc1(blocks)
    elif name == "DXT5":
        colour = encode_bc1(blocks)
        alpha = encode_bc4_channel(blocks[:, :, 3])
        flat = np.concatenate([alpha, colour], axis=1)
    elif name == "ATI1":
        flat = encode_bc4_channel(blocks[:, :, 0])
    elif name == "ATI2":
        r = encode_bc4_channel(blocks[:, :, 0])
        g = encode_bc4_channel(blocks[:, :, 1])
        flat = np.concatenate([r, g], axis=1)
    elif name == "RGBA8":
        px = blocks[:, :, [2, 1, 0, 3]]                     # 写 BGRA
        flat = px.reshape(n, 4)
    else:
        _die("未知格式 %r" % fmt_id)
    return flat.reshape(by_n, bx_n, bpb)


# ============================================================================
# .tex 读写
# ============================================================================

@dataclass
class MipInfo:
    index: int
    width: int
    height: int
    offset: int
    size: int
    data: bytes


@dataclass
class TexInfo:
    version: int
    unk1: int
    unused: int
    alpha_flags: int
    unk2: int
    unk3: int
    width: int
    height: int
    format_id: int
    mip_count: int
    overall: int
    header_size: int
    mips: list = field(default_factory=list)
    raw_size: int = 0

    @property
    def format_name(self) -> str:
        return FORMATS.get(self.format_id, ("?0x%02X" % self.format_id,))[0]

    def __str__(self) -> str:
        lines = [
            "version=%d unk1=0x%03X unused=%d alphaFlags=%d unk2=%d unk3=0x%04X"
            % (self.version, self.unk1, self.unused, self.alpha_flags, self.unk2, self.unk3),
            "尺寸=%dx%d 格式=0x%02X(%s) mip数=%d overall=%d 头部=%d 文件=%d"
            % (self.width, self.height, self.format_id, self.format_name,
               self.mip_count, self.overall, self.header_size, self.raw_size),
        ]
        for m in self.mips:
            lines.append("  mip%d %4dx%-4d off=%-8d size=%-8d" %
                         (m.index, m.width, m.height, m.offset, m.size))
        return "\n".join(lines)


def parse_tex(data: bytes) -> TexInfo:
    """解析 .tex 字节流。失败抛 ValueError。"""
    if len(data) < 20:
        _die("文件太小（%d 字节）" % len(data))
    if data[:4] != b"TEX\x00":
        _die("magic 不是 TEX\\0（实际 %r）" % data[:4])

    v1, v2, v3, overall = struct.unpack_from("<IIII", data, 4)
    info = TexInfo(
        version=v1 & 0xFFF,
        unk1=(v1 >> 12) & 0xFFF,
        unused=(v1 >> 24) & 0xF,
        alpha_flags=(v1 >> 28) & 0xF,
        mip_count=v2 & 0x3F,
        width=(v2 >> 6) & 0x1FFF,
        height=(v2 >> 19) & 0x1FFF,
        unk2=v3 & 0xFF,
        format_id=(v3 >> 8) & 0xFF,
        unk3=(v3 >> 16) & 0xFFFF,
        overall=overall,
        header_size=20 + 4 * (v2 & 0x3F),
        raw_size=len(data),
    )
    if info.version != VERSION_MHGU:
        _die("version=%d 不是 MHGU(160)，本工具不支持" % info.version)
    if info.format_id not in FORMATS:
        _die("未知格式 0x%02X" % info.format_id)
    if info.mip_count == 0:
        _die("mipCount=0")

    offs = list(struct.unpack_from("<%dI" % info.mip_count, data, 20))
    base = info.header_size
    for i, off in enumerate(offs):
        nxt = offs[i + 1] if i + 1 < info.mip_count else info.overall
        size = nxt - off
        if size < 0:
            _die("mip%d 段大小为负" % i)
        start = base + off
        if start + size > len(data):
            _die("mip%d 数据越界（%d+%d > %d）" % (i, start, size, len(data)))
        mw = max(1, info.width >> i)
        mh = max(1, info.height >> i)
        info.mips.append(MipInfo(i, mw, mh, off, size, data[start:start + size]))
    return info


def decode_mip(info: TexInfo, mip_index: int = 0) -> np.ndarray:
    """解码指定 mip，返回 (h,w,4) uint8 RGBA。"""
    m = info.mips[mip_index]
    name, bw, bh, bpb = FORMATS[info.format_id]
    blocks = deswizzle_mip(m.data, m.width, m.height, bw, bh, bpb)
    return decode_blocks(blocks, info.format_id, m.width, m.height)


def decode_tex(info: TexInfo, mip_index: int = 0) -> Image.Image:
    """解码成 PIL Image（RGBA）。"""
    rgba = decode_mip(info, mip_index)
    return Image.frombytes("RGBA", (rgba.shape[1], rgba.shape[0]), rgba.tobytes())


def _build_mip_chain(rgba: np.ndarray, fmt_id: int, mip_count: int,
                     channel_packed_alpha: bool = False) -> list[tuple[int, int, bytes]]:
    """生成 mip 链，返回 [(宽, 高, swizzled 字节), ...]。"""
    name, bw, bh, bpb = FORMATS[fmt_id]
    h, w = rgba.shape[:2]
    img = Image.frombytes("RGBA", (w, h), rgba.tobytes())
    out = []
    for i in range(mip_count):
        mw = max(1, w >> i)
        mh = max(1, h >> i)
        if i == 0:
            cur = img
        elif channel_packed_alpha:
            # Material alpha can be a data channel (e.g. specular), not opacity.
            # PIL's RGBA resize premultiplies and destroys RGB wherever alpha=0.
            cur = Image.merge('RGBA', [band.resize((mw,mh),Image.Resampling.LANCZOS) for band in img.split()])
        else:
            cur = img.resize((mw, mh), Image.Resampling.LANCZOS)
        arr = np.asarray(cur.convert("RGBA"), dtype=np.uint8)[:mh, :mw]
        blocks = encode_blocks(arr, fmt_id)
        out.append((mw, mh, swizzle_mip(blocks, mw, mh, bw, bh, bpb)))
    return out


def _pack_tex(width: int, height: int, mip_count: int, fmt_id: int,
              offsets: list, payload: bytes, unk1: int, unused: int,
              alpha_flags: int, unk2: int, unk3: int) -> bytes:
    """按 .tex 结构打包头部 + mip 偏移表 + 像素数据。"""
    v1 = ((VERSION_MHGU & 0xFFF) | ((unk1 & 0xFFF) << 12)
          | ((unused & 0xF) << 24) | ((alpha_flags & 0xF) << 28))
    v2 = ((mip_count & 0x3F) | ((width & 0x1FFF) << 6) | ((height & 0x1FFF) << 19))
    v3 = ((unk2 & 0xFF) | ((fmt_id & 0xFF) << 8) | ((unk3 & 0xFFFF) << 16))

    out = bytearray()
    out += struct.pack("<IIII", MAGIC, v1, v2, v3)
    out += struct.pack("<I", len(payload))
    for o in offsets:
        out += struct.pack("<I", o)
    out += payload
    return bytes(out)


def rebuild_raw(info: TexInfo) -> bytes:
    """用 info 里已有的（未重编码的）DXT 块重新组装 .tex 字节流。

    对真实样本，输出应与原文件逐字节相同 —— 这是"格式理解正确"的强验证。
    也可用于「只替换某几个 mip 的块、其余原样保留」的场景。
    """
    name, bw, bh, bpb = FORMATS[info.format_id]
    payload = bytearray()
    offsets = []
    for m in info.mips:
        blocks = deswizzle_mip(m.data, m.width, m.height, bw, bh, bpb)
        pbx, pby = padded_block_dims(m.width, m.height, bw, bh, bpb)
        full = np.zeros((pby, pbx, bpb), dtype=np.uint8)
        full[:blocks.shape[0], :blocks.shape[1], :] = blocks
        blob = swizzle_mip(full, m.width, m.height, bw, bh, bpb)
        offsets.append(len(payload))
        payload += blob
    return _pack_tex(info.width, info.height, info.mip_count, info.format_id,
                     offsets, bytes(payload), info.unk1, info.unused,
                     info.alpha_flags, info.unk2, info.unk3)


def encode_tex(image, fmt: str | int = "DXT5", mip_count: Optional[int] = None,
               *, unk1: int = CONST_UNK1, unused: int = CONST_UNUSED,
               alpha_flags: int = CONST_ALPHA_FLAGS, unk2: int = CONST_UNK2,
               unk3: int = CONST_UNK3, channel_packed_alpha: bool = False) -> bytes:
    """把一张图编码成 MHGU .tex 字节流。

    参数
    ----
    image      : PIL.Image / PNG 路径 / (h,w,4) numpy 数组
    fmt        : "DXT1"/"DXT5"/"ATI1"/"ATI2"/"RGBA8" 或格式 id
    mip_count  : mip 层数；None = 完整链（log2(max(w,h))+1，与样本一致）
    其余参数   : 头部常量，默认取实测值
    """
    if isinstance(fmt, str):
        fmt_id = NAME_TO_ID.get(fmt.upper())
        if fmt_id is None:
            _die("未知格式名 %r；可选 %s" % (fmt, sorted(NAME_TO_ID)))
    else:
        fmt_id = fmt
        if fmt_id not in FORMATS:
            _die("未知格式 id 0x%02X" % fmt_id)

    if isinstance(image, str):
        image = Image.open(image)
    if isinstance(image, Image.Image):
        rgba = np.asarray(image.convert("RGBA"), dtype=np.uint8)
    else:
        rgba = np.asarray(image, dtype=np.uint8)
        if rgba.ndim != 3 or rgba.shape[2] != 4:
            _die("numpy 输入必须是 (h,w,4) RGBA")
    h, w = rgba.shape[:2]
    _check_dimensions(w, h, fmt_id)

    if mip_count is None:
        mip_count = max(w, h).bit_length()      # 128 -> 8, 64 -> 7
    if mip_count < 1:
        _die("mip_count 必须 >= 1")

    mips = _build_mip_chain(rgba, fmt_id, mip_count, channel_packed_alpha)

    offsets = []
    payload = bytearray()
    for (mw, mh, blob) in mips:
        offsets.append(len(payload))
        payload += blob

    return _pack_tex(w, h, mip_count, fmt_id, offsets, bytes(payload),
                     unk1, unused, alpha_flags, unk2, unk3)


def _check_dimensions(w: int, h: int, fmt_id: int) -> None:
    """检查尺寸是否满足 block-linear 的 GOB 分组要求（GOB 行数必须是 2 的幂）。"""
    name, bw, bh, bpb = FORMATS[fmt_id]
    _, gh = gob_dims(bpb)
    if w % bw or h % bh:
        _die("尺寸 %dx%d 不是块尺寸 %dx%d 的整数倍" % (w, h, bw, bh))
    by = max(1, (h + bh - 1) // bh)
    by_pad = max(1, (by + gh - 1) // gh * gh)
    gobs = by_pad // gh
    if gobs & (gobs - 1):
        _die("高度 %d 像素 → %d 个 GOB 行（不是 2 的幂）。%s 格式要求高度为 %d / %d / %d …"
             % (h, gobs, name, 8 * bh, 16 * bh, 32 * bh))


def encode_like(template: bytes | TexInfo, image, *, keep_mips: bool = True,
                verbose: bool = False) -> bytes:
    """按模板 .tex 的格式与尺寸编码输入图（自动缩放）——换贴图场景的首选。

    返回：新的 .tex 字节流。
    """
    info = template if isinstance(template, TexInfo) else parse_tex(template)
    if isinstance(image, str):
        image = Image.open(image)
    if isinstance(image, np.ndarray):
        image = Image.frombytes("RGBA", (image.shape[1], image.shape[0]), image.tobytes())
    if image.size != (info.width, info.height):
        if verbose:
            print("  缩放输入 %s -> %dx%d" % (image.size, info.width, info.height))
        image = image.convert("RGBA").resize((info.width, info.height), Image.LANCZOS)
    mips = info.mip_count if keep_mips else 1
    return encode_tex(image, fmt=info.format_id, mip_count=mips,
                      unk1=info.unk1, unused=info.unused, alpha_flags=info.alpha_flags,
                      unk2=info.unk2, unk3=info.unk3)


# ============================================================================
# 命令行
# ============================================================================

def _cmd_info(args) -> int:
    with open(args.input, "rb") as f:
        info = parse_tex(f.read())
    print(info)
    return 0


def _cmd_decode(args) -> int:
    with open(args.input, "rb") as f:
        info = parse_tex(f.read())
    img = decode_tex(info, args.mip)
    img.save(args.output, "PNG")
    print("已解码 %s -> %s  (%dx%d %s mip%d)"
          % (args.input, args.output, info.width, info.height, info.format_name, args.mip))
    return 0


def _cmd_encode(args) -> int:
    img = Image.open(args.input)
    data = encode_tex(img, fmt=args.fmt, mip_count=args.mips)
    with open(args.output, "wb") as f:
        f.write(data)
    print("已编码 %s(%dx%d) -> %s  fmt=%s mips=%s 大小=%d"
          % (args.input, img.width, img.height, args.output, args.fmt, args.mips, len(data)))
    return 0


def _cmd_encode_like(args) -> int:
    with open(args.template, "rb") as f:
        tpl = f.read()
    info = parse_tex(tpl)
    data = encode_like(info, args.input, verbose=True)
    with open(args.output, "wb") as f:
        f.write(data)
    print("已按模板编码 -> %s  模板=%s(%dx%d %s mips=%d) 大小=%d（模板 %d）"
          % (args.output, args.template, info.width, info.height, info.format_name,
             info.mip_count, len(data), len(tpl)))
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="MHGU .tex 编码/解码工具")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("info", help="打印 .tex 头部与 mip 表")
    s.add_argument("input")
    s.set_defaults(func=_cmd_info)

    s = sub.add_parser("decode", help=".tex -> .png")
    s.add_argument("input")
    s.add_argument("output")
    s.add_argument("--mip", type=int, default=0)
    s.set_defaults(func=_cmd_decode)

    s = sub.add_parser("encode", help=".png -> .tex")
    s.add_argument("input")
    s.add_argument("output")
    s.add_argument("--fmt", default="DXT5")
    s.add_argument("--mips", type=int, default=None)
    s.set_defaults(func=_cmd_encode)

    s = sub.add_parser("encode-like", help="按模板 .tex 的格式/尺寸编码 .png")
    s.add_argument("template")
    s.add_argument("input")
    s.add_argument("output")
    s.set_defaults(func=_cmd_encode_like)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
