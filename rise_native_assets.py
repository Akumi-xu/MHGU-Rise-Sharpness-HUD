"""Transcode the local Switch Sunbreak sharpness HUD into GU quest resources."""

import argparse
from pathlib import Path
import struct
import sys
import zlib

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
TOOLS = HERE / "tools"
if not TOOLS.is_dir():
    TOOLS = HERE.parents[1] / "06_tools"
sys.path[:0] = [str(TOOLS), str(TOOLS / "appearance_studio/vendor")]
from rise_hud_inputs import decode_rise_texture, read_dump
from make_hud_patch import parse, write
from modpack import write_mod_zip
from rise_sharpness_fx import (
    ATLAS_SIZE, FILL_Y, MAIN_ORIGIN, MAIN_SIZE, TIP_SIZE, TIP_Y, RiseGui,
    bake_effects, c_string, u32, wide_string,
)
from texwrite import encode_tex

RISE_GUI = "gui/04_quest/hud/sharpness.gui.400022"
RISE_TEX = "gui/80_texture/hud1_iam.tex.28"
RISE_BREAK = "gui/80_texture/break_iam.tex.28"
TEXTURE = "GUI/99_texture/RiseSharpness"
TEXTURE_FX = "GUI/99_texture/RiseSharpnessFX"
LANGUAGES = ("chS", "chT", "eng", "fre", "ger", "ita", "spa")
IMAGE_ID = 0x5200
MOD_NAME = "MHGU_Rise_Sharpness"

# Fit between the stamina frame and the lit Spirit Gauge at the source aspect ratio.
FRAME = (4, 4, 140, 32)
EMPTY = (148, 12, 156, 20)
FRAME_X, FRAME_Y = -7.75, -6.75
FRAME_H = 34
FRAME_W = FRAME_H * 204 / 42
# The flat blade's alpha edges center at 21 in the 42-unit Rise layout.
# The source fill centers at 19 + 10/2, so move the fill and recess up 3.
CHANNEL_Y = -3
SCALE_X, SCALE_Y = FRAME_W / 204, FRAME_H / 42
BAND_X, BAND_Y = FRAME_X + 46 * SCALE_X, FRAME_Y + (19 + CHANNEL_Y) * SCALE_Y
BAND_W, BAND_H = 120 * SCALE_X, 10 * SCALE_Y


def rise_atlases(dump):
    files = read_dump(dump, (RISE_GUI, RISE_TEX, RISE_BREAK))
    layout = RiseGui(files[RISE_GUI])
    gui = layout.data
    base = layout.children("pnl_SharpnessBase")["tex_SharpnessBase"]
    gauge = layout.children("pnl_SharpGauge")
    if wide_string(gui, base["Texture"]).lower() + ".28" != RISE_TEX:
        raise ValueError("Rise sharpness texture binding changed")
    uv = tuple(base[key] for key in ("U0", "V0", "U1", "V1"))
    if (uv, struct.unpack_from("<2f", gui, base["Size"]),
            struct.unpack_from("<3f", gui, base["Rotation"])) != (
            (376, 472, 511, 499), (204.0, 42.0), (-180.0, 0.0, 0.0)):
        raise ValueError("Unexpected Rise sword geometry")
    source = decode_rise_texture(files[RISE_TEX])
    breaks = decode_rise_texture(files[RISE_BREAK])
    sprite = source.crop((uv[0], uv[1], uv[2] + 1, uv[3] + 1))
    sprite = sprite.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    # Match the GU HUD texture declaration and NX block layout.
    atlas = Image.new("RGBA", (512, 512))
    atlas.paste(sprite, FRAME[:2])

    # Rise authors the black recess and color fills as separate GUI rectangles.
    back = gauge["rect_Back"]
    bx, by = struct.unpack_from("<2f", gui, back["Position"])
    by += CHANNEL_Y
    bw, bh = struct.unpack_from("<2f", gui, back["Size"])
    draw = ImageDraw.Draw(atlas)
    draw.rectangle(
        (FRAME[0] + round(bx / 1.5), FRAME[1] + round(by / 1.5),
         FRAME[0] + round((bx + bw) / 1.5) - 1, FRAME[1] + round((by + bh) / 1.5) - 1),
        fill=tuple(gui[back["Color"]:back["Color"] + 4]),
    )
    colors = []
    for name in ("Red", "Orange", "Yellow", "Green", "Blue", "White"):
        color_offset = gauge["rect_" + name]["Color"]
        colors.append(tuple(gui[color_offset:color_offset + 4]))
    # This Switch GUI has six rectangles. GU has a seventh active tier.
    colors.append((176, 108, 255, 255))
    for index, color in enumerate(colors):
        left = index * 16
        draw.rectangle((left, 40, left + 15, 55), fill=color)
    return atlas, bake_effects(layout, source, breaks, CHANNEL_Y)


def patch_layout(original):
    if original[:8] != struct.pack("<4sI", b"GUI\0", 141077):
        raise ValueError("Unexpected GU quest HUD revision")
    raw = bytearray(original)
    names, _, _, common, vectors = struct.unpack_from("<5I", original, 0x104)

    def rows(pointer, count, stride):
        start = u32(original, pointer)
        return [bytearray(original[i:i + stride])
                for i in range(start, start + u32(original, count) * stride, stride)]

    def add(blob):
        raw.extend(b"\0" * (-len(raw) % 4))
        offset = len(raw)
        raw.extend(blob)
        return offset

    def save_table(pointer, count, table):
        struct.pack_into("<I", raw, pointer, add(b"".join(table)))
        struct.pack_into("<I", raw, count, len(table))

    def label(row, field):
        return c_string(raw, names + u32(row, field))

    def set_property(row, fmt, value, pool):
        struct.pack_into("<I", row, 16, add(struct.pack(fmt, *value)) - pool)

    scenes = rows(0xA4, 0x28, 24)
    objects = rows(0xAC, 0x30, 36)
    states = rows(0xB0, 0x34, 16)
    properties = rows(0xB4, 0x38, 20)
    tracks = rows(0xB8, 0x3C, 24)
    image_records = rows(0xE8, 0x70, 64)

    scene = next(row for row in scenes if label(row, 16) == "sharp")
    first = u32(scene, 12)
    count, frames = struct.unpack_from("<HH", scene, 4)
    if count != 4 or frames != 15:
        raise ValueError("Unexpected GU sharp scene structure")
    root, body, glow, edge = objects[first:first + count]
    if tuple(label(row, 16) for row in (body, glow, edge)) != (
            "Txt_sharp", "Txt_sharpefx", "Txt_sharpEdge"):
        raise ValueError("Unexpected GU sharp scene components")

    # GUI image records store a relative path in the common string pool.
    path = add(TEXTURE.replace("/", "\\").encode("ascii") + b"\0")
    fx_path = add(TEXTURE_FX.replace("/", "\\").encode("ascii") + b"\0")
    for index in range(11):
        record = image_records[4].copy()
        struct.pack_into("<I", record, 0, IMAGE_ID + index)
        image_path = path if index < 8 else fx_path
        if index >= 8:
            struct.pack_into("<HH", record, 0x0C, ATLAS_SIZE, ATLAS_SIZE)
            struct.pack_into("<2f", record, 0x20, 1 / ATLAS_SIZE, 1 / ATLAS_SIZE)
        struct.pack_into("<2I", record, 0x2C, image_path - names, 0)
        image_records.append(record)

    def object_properties(row):
        start = u32(row, 24)
        return properties[start:start + row[4]]

    def configure(row, updates):
        for prop in object_properties(row):
            key = label(prop, 12)
            if key in updates:
                set_property(prop, *updates[key])

    def update_states(row, rect):
        start = u32(row, 28)
        for state in states[start:start + frames]:
            for prop in properties[u32(state, 8):u32(state, 8) + state[2]]:
                if label(prop, 12) == "mTextureRect":
                    set_property(prop, "<4f", rect, vectors)
            # The native green-state rect track points into the GU sword atlas.
            if row is body and state[3]:
                last_track = tracks[u32(state, 12) + state[3] - 1]
                if label(last_track, 12) == "mTextureRect":
                    state[3] -= 1

    for row, rect in ((body, FRAME), (glow, EMPTY), (edge, EMPTY)):
        configure(row, {
            "Size": ("<4f", (FRAME_W, FRAME_H, 0, 0), vectors),
            "Texture": ("<I", (IMAGE_ID,), common),
            "mTextureRect": ("<4f", rect, vectors),
        })
        update_states(row, rect)
    configure(body, {
        "PosX": ("<f", (FRAME_X,), common),
        "PosY": ("<f", (FRAME_Y,), common),
    })

    insert_at = first + count
    clones = 10
    for row in objects:
        for field in (8, 12):
            index = u32(row, field)
            if insert_at <= index < len(objects):
                struct.pack_into("<I", row, field, index + clones)
    for row in scenes:
        if u32(row, 12) >= insert_at:
            struct.pack_into("<I", row, 12, u32(row, 12) + clones)
    struct.pack_into("<H", scene, 4, count + clones)
    # The native traversal reserves one entry for each drawable child.
    struct.pack_into("<H", scene, 8, struct.unpack_from("<H", scene, 8)[0] + clones)
    struct.pack_into("<I", edge, 8, insert_at)
    def add_child(index, name, position, size, rect, priority):
        row = body.copy()
        # Each sibling shares the native group's transform and visibility.
        row[0] = 5 + index
        struct.pack_into("<2I", row, 8, insert_at + index + 1 if index + 1 < clones else 0xFFFFFFFF,
                         0xFFFFFFFF)
        new_name = add(name.encode("ascii") + b"\0")
        props = [prop.copy() for prop in object_properties(body)]
        struct.pack_into("<I", row, 16, new_name - names)
        struct.pack_into("<2I", row, 24, len(properties), len(states))
        properties.extend(props)
        # Give the clones the same starting state length as their parent.
        states.extend(bytearray(states[u32(root, 28) + i]) for i in range(frames))
        configure(row, {
            "PosX": ("<f", (position[0],), common),
            "PosY": ("<f", (position[1],), common),
            "Size": ("<4f", (*size, 0, 0), vectors),
            "Priority": ("<I", (priority,), common),
            "Texture": ("<I", (IMAGE_ID + index + 1,), common),
            "mTextureRect": ("<4f", rect, vectors),
        })
        objects.insert(insert_at + index, row)

    for index in range(7):
        left = index * 16
        add_child(index, f"Txt_rise_band{index}", (BAND_X, BAND_Y), (BAND_W, BAND_H),
                  (left + 4, 44, left + 12, 52), 3)
    fx_y = FRAME_Y + MAIN_ORIGIN[1] * SCALE_Y
    add_child(7, "Txt_rise_light", (FRAME_X + MAIN_ORIGIN[0] * SCALE_X, fx_y),
              (MAIN_SIZE[0] * SCALE_X, MAIN_SIZE[1] * SCALE_Y),
              (2, 2, MAIN_SIZE[0] + 2, MAIN_SIZE[1] + 2), 5)
    add_child(8, "Txt_rise_tip", (BAND_X - TIP_SIZE[0] * SCALE_X / 2, fx_y),
              (TIP_SIZE[0] * SCALE_X, TIP_SIZE[1] * SCALE_Y),
              (2, TIP_Y + 2, TIP_SIZE[0] + 2, TIP_Y + TIP_SIZE[1] + 2), 6)
    add_child(9, "Txt_rise_heal", (BAND_X, BAND_Y), (BAND_W, BAND_H),
              (2, FILL_Y + 2, 6, FILL_Y + 6), 4)

    save_table(0xA4, 0x28, scenes)
    save_table(0xAC, 0x30, objects)
    save_table(0xB0, 0x34, states)
    save_table(0xB4, 0x38, properties)
    save_table(0xE8, 0x70, image_records)
    raw.extend(b"\0" * (-len(raw) % 16))
    struct.pack_into("<I", raw, 8, len(raw))
    return raw


def build(dump, romfs, destination):
    texture_path = destination / (TEXTURE + ".tex")
    texture_path.parent.mkdir(parents=True, exist_ok=True)
    atlas, fx = rise_atlases(dump)
    texture_path.write_bytes(encode_tex(atlas, "DXT5", mip_count=1))
    (destination / (TEXTURE_FX + ".tex")).write_bytes(encode_tex(fx, "DXT5", mip_count=1))
    for language in LANGUAGES:
        relative = Path(language) / "arc" / f"quest_{language}.arc"
        version, entries = parse(romfs / relative)
        [hud] = [entry for entry in entries if entry["name"].endswith(r"\hud\hud0")]
        data = patch_layout(zlib.decompress(hud["blob"]))
        hud["blob"], hud["dsize"] = zlib.compress(data, 9), len(data)
        out = destination / relative
        out.parent.mkdir(parents=True, exist_ok=True)
        write(out, version, entries)
        print(f"{relative}: hud0 {len(data)} bytes")


def package(destination, plugin, out):
    files = [Path(locale) / "arc" / f"quest_{locale}.arc" for locale in LANGUAGES]
    files.extend(Path(name + ".tex") for name in (TEXTURE, TEXTURE_FX))
    entries = [(str(destination / path), f"romfs/nativeNX/{path.as_posix()}") for path in files]
    entries.append((str(plugin), "romfs/nativeNX/plugins/rise_sharpness_native.nro"))
    notes = """MHGU 崛起原生斩味条 v1.1.2-Recomp

退出游戏后，把解压出的 MHGU_Rise_Sharpness 文件夹放入 mhgurecomp.exe 旁的 mods 目录。
已有旧版时，请整夹替换，确保新贴图、布局和插件一起更新。
安装前请在 MOD 列表停用 world-sharpness-gauge、旧版斩味条及其他修改同一斩味节点的 MOD。
卸载时移出 MHGU_Rise_Sharpness 文件夹，重启游戏即可。

剑框与磨刀、斩味消耗、掉档光效来自本机《崛起：曙光》Switch 转储。
斩味条按《崛起》剑框的 204:42 比例显示，色带和内槽在剑身内上下居中。
剑框、色带和光效一同上移，给太刀开刃后的气刃槽留出间距。
GU 的实时斩味决定色带与光效。
支持包内七个 GU 语言目录。已验证 Windows Recomp 0.18.1（Forge 2.0.0）。
光效已按 GU 相邻 HUD 的间距裁切。手机 Recomp、Eden、Switch 和联机未测试。
素材来自本机游戏转储，请留作本地使用。
"""
    write_mod_zip(str(out), MOD_NAME, entries, notes, readme_name="说明.txt")
    print(f"Packaged {out}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("dump", "romfs", "destination"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--plugin", type=Path)
    parser.add_argument("--package", type=Path)
    args = parser.parse_args()
    if bool(args.plugin) != bool(args.package):
        parser.error("--plugin and --package must be provided together")
    if args.plugin is not None and not args.plugin.is_file():
        parser.error(f"missing native build: {args.plugin}")
    build(args.dump, args.romfs, args.destination)
    if args.package is not None:
        package(args.destination, args.plugin, args.package)
