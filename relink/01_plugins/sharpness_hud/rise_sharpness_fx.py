"""Read Switch sharpness animation clips and bake their sprites for GU."""

from dataclasses import dataclass
import struct

from PIL import Image, ImageChops, ImageDraw


TIERS = ("RED", "ORANGE", "YELLOW", "GREEN", "BLUE", "WHITE")
ATLAS_SIZE = 2048
MAIN_SIZE = (224, 40)
MAIN_ORIGIN = (0, 2)
MAIN_STRIDE = (228, 44)
MAIN_FRAMES = 47
TIP_SIZE = (24, 40)
TIP_STRIDE = (28, 44)
TIP_Y = 1600
TIP_FRAMES = 36
FILL_Y = 1776


def u32(data, offset):
    return struct.unpack_from("<I", data, offset)[0]


def u64(data, offset):
    return struct.unpack_from("<Q", data, offset)[0]


def c_string(data, offset):
    return data[offset:data.index(b"\0", offset)].decode("ascii")


def wide_string(data, offset):
    for end in range(offset, len(data) - 1, 2):
        if data[end:end + 2] == b"\0\0":
            return data[offset:end].decode("utf-16le")
    raise ValueError("Unterminated Rise GUI string")


@dataclass(frozen=True)
class Curve:
    keys: tuple

    def at(self, frame, default):
        if not self.keys:
            return default
        for left, right in zip(self.keys, self.keys[1:]):
            start, mode, a = left
            end, _, b = right
            if frame < end:
                if mode == 1 or frame <= start:
                    return a
                return a + (b - a) * (frame - start) / (end - start)
        return self.keys[-1][2]


class RiseGui:
    def __init__(self, data):
        self.version, magic = struct.unpack_from("<I4s", data)
        if self.version not in (400022, 430033) or magic != b"GUIR":
            raise ValueError("Unexpected Rise GUI revision")
        self.data = data
        start = u64(data, 0x30)
        self.panels = {}
        newer = self.version == 430033
        for index in range(u64(data, 0x48 if newer else 0x40)):
            at = u64(data, 0x50 + 8 * index) if newer else start + 48 * index
            self.panels[wide_string(data, u64(data, at + 16))] = at

    def children(self, panel):
        data = self.data
        child_table = u64(data, self.panels[panel] + 32)
        nodes = {}
        for i in range(u64(data, child_table)):
            child = u64(data, child_table + 8 + 8 * i)
            attrs = u64(data, child + 64)
            properties = {}
            for j in range(u64(data, attrs)):
                stride = 32 if self.version == 430033 else 24
                _, name, value = struct.unpack_from("<I4xQQ", data, attrs + 8 + stride * j)
                properties[c_string(data, name)] = value
            nodes[wide_string(data, u64(data, child + 48))] = properties
        return nodes

    def clip(self, panel, name, expected_duration):
        data = self.data
        table = u64(data, self.panels[panel] + 40)
        for i in range(u32(data, table + 4)):
            ref = u64(data, table + 8 + 8 * i)
            if wide_string(data, u64(data, ref + 24)) == name:
                return self._tracks(ref + 40, expected_duration)
        raise ValueError(f"Missing Rise clip {panel}/{name}")

    def _tracks(self, start, expected_duration):
        data = self.data
        magic, version, duration, nodes, properties, keys = struct.unpack_from(
            "<4sIf3I", data, start)
        if (magic, version, duration) != (b"CLIP", self.version // 10000, expected_duration):
            raise ValueError("Unexpected Rise sharpness timeline")
        offsets = struct.unpack_from("<11Q", data, start + 24)
        node, prop, key = offsets[:3]
        ascii_names, wide_names = offsets[7:9]
        if (prop - node, key - prop) != (nodes * 40, properties * 72):
            raise ValueError("Unexpected compact CLIP table stride")

        def property_curves(index, prefix=""):
            at = start + prop + index * 72
            name = prefix + c_string(data, start + ascii_names + u64(data, at + 16))
            first = u64(data, at + 32)
            count, _, _, kind = struct.unpack_from("<HhHB", data, at + 40)
            if version == 43:
                kind = data[at + 45]
            if kind in (22, 24, 28, 31):
                for child in range(first, first + count):
                    yield from property_curves(child, name + ".")
                return
            fmt = {1: "<B", 3: "<B", 4: "<H", 7: "<I", 10: "<d"}[kind]
            if first + count > keys:
                raise ValueError(f"CLIP key range for {name} exceeds the key table")
            samples = []
            for i in range(first, first + count):
                record = start + key + 32 * i
                time, _, flags = struct.unpack_from("<ffI", data, record)
                mode = flags & 255
                if mode not in (1, 2):
                    raise ValueError(f"Unsupported sharpness interpolation {mode} for {name}")
                value, = struct.unpack_from(fmt, data, record + 16)
                samples.append((time, mode, value))
            yield name, Curve(tuple(samples))

        result = {}
        for i in range(nodes):
            at = start + node + i * 40
            count, = struct.unpack_from("<H", data, at + 2)
            node_name = wide_string(data, start + wide_names + 2 * u64(data, at + 16))
            first = u64(data, at + 32)
            result[node_name] = {
                prop_name: curve for j in range(first, first + count)
                for prop_name, curve in property_curves(j)
            }
        return result

    def size(self, node):
        return struct.unpack_from("<2f", self.data, node["Size"])

    def position(self, node):
        return struct.unpack_from("<2f", self.data, node["Position"])


def sample(tracks, name, frame, default):
    curve = tracks.get(name)
    return curve.at(frame, default) if curve else default


def color(tracks, frame):
    return tuple(round(sample(tracks, "Color." + c, frame, 255)) for c in "rgba")


def crop_sprite(image, node):
    u0, v0, u1, v1 = (node[key] for key in ("U0", "V0", "U1", "V1"))
    return image.crop((u0, v0, u1 + 1, v1 + 1))


def paint(canvas, art, center, dimensions, rgba, angle=0):
    if rgba[3] == 0:
        return
    size = tuple(max(1, round(n)) for n in dimensions)
    art = art.resize(size, Image.Resampling.BILINEAR)
    layer = ImageChops.multiply(art, Image.new("RGBA", size, rgba))
    if angle:
        layer = layer.rotate(-angle, Image.Resampling.BICUBIC, expand=True)
    left, top = (round(n - d / 2) for n, d in zip(center, layer.size))
    canvas.alpha_composite(layer, (left, top))


def fade_border(frame):
    # Keep filtering at the edge of the clip clear of the adjacent GU HUD rows.
    alpha = frame.getchannel("A")
    alpha.paste(0, (0, 0, frame.width, 3))
    alpha.paste(0, (0, frame.height - 3, frame.width, frame.height))
    for y in (3, frame.height - 4):
        line = alpha.crop((0, y, frame.width, y + 1))
        alpha.paste(line.point(lambda a: a // 2), (0, y))
    frame.putalpha(alpha)
    return frame


def bake_effects(gui, hud, breaks, channel_y_offset):
    atlas = Image.new("RGBA", (ATLAS_SIZE, ATLAS_SIZE))
    recovery_panel = gui.children("pnl_RecoveryEffect")
    sharp_panel = gui.children("pnl_SharpEffect")
    tip_node = gui.children("pnl_TipEffect")["tex_TipEffect"]
    cross_node = recovery_panel["tex_CrossEffect"]
    circle_node = recovery_panel["crcl_CircleEffect"]
    overall_node = sharp_panel["tex_Overall"]
    glow_node = sharp_panel["tex_Glow"]
    tip = crop_sprite(hud, tip_node)
    cross = crop_sprite(breaks, cross_node)
    glow = crop_sprite(breaks, glow_node).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    inner = struct.unpack("<d", struct.pack("<Q", circle_node["InnerRatio"]))[0]
    sides = circle_node["Subdiv"]
    if not 0 < inner < 1 or sides < 3:
        raise ValueError("Unexpected Rise recovery ring")
    # The recovery circle is a native GUI primitive with no texture.
    ring = Image.new("RGBA", (256, 256), (255, 255, 255, 0))
    ring_mask = ring.getchannel("A")
    ring_draw = ImageDraw.Draw(ring_mask)
    ring_draw.regular_polygon((127.5, 127.5, 127), sides, fill=255)
    ring_draw.regular_polygon((127.5, 127.5, 127 * inner), sides, fill=0)
    ring.putalpha(ring_mask)
    sharp_recovery = gui.clip("pnl_SharpEffect", "RECOVERY", 19)
    sparks = gui.clip("pnl_RecoveryEffect", "RECOVERY", 46)
    recover_fill = gui.clip("pnl_SharpGauge", "RECOVERY", 23)["rect_Recovery"]

    def draw(canvas, node, tracks, art, frame, angle=0):
        x, y = gui.position(node)
        width, height = gui.size(node)
        paint(canvas, art, (x - MAIN_ORIGIN[0], y - MAIN_ORIGIN[1]), (
            sample(tracks, "Size.w", frame, width),
            sample(tracks, "Size.h", frame, height),
        ), color(tracks, frame), angle)

    main_clips = [sharp_recovery] + [
        gui.clip("pnl_SharpEffect", tier + "_DOWN", 46) for tier in TIERS[1:]
    ]
    for index, clip in enumerate(main_clips):
        for frame in range(MAIN_FRAMES):
            canvas = Image.new("RGBA", MAIN_SIZE)
            tracks = clip["tex_Overall"]
            # Recovery leaves UV unkeyed. The first Break tile is the intact white flash.
            box = [round(sample(tracks, n, frame, v))
                   for n, v in zip(("U0", "V0", "U1", "V1"), (0, 0, 167, 63))]
            sprite = breaks.crop((box[0], box[1], box[2] + 1, box[3] + 1))
            draw(canvas, overall_node, tracks, sprite.transpose(Image.Transpose.FLIP_TOP_BOTTOM), frame)
            draw(canvas, glow_node, clip["tex_Glow"], glow, frame)
            if index == 0:
                draw(canvas, cross_node, sparks["tex_CrossEffect"], cross, frame,
                     sample(sparks["tex_CrossEffect"], "Rotation.z", frame, 0))
                draw(canvas, circle_node, sparks["crcl_CircleEffect"], ring, frame)
                fill = Image.new("RGBA", (8, 8), color(recover_fill, frame))
                atlas.paste(fill, (frame * 8, FILL_Y))
            slot = index * MAIN_FRAMES + frame
            atlas.paste(fade_border(canvas), (
                slot % 8 * MAIN_STRIDE[0] + 2, slot // 8 * MAIN_STRIDE[1] + 2))

    for index, tier in enumerate(TIERS):
        tracks = gui.clip("pnl_TipEffect", tier, 80)["tex_TipEffect"]
        for frame in range(TIP_FRAMES):
            canvas = Image.new("RGBA", TIP_SIZE)
            center_y = gui.position(tip_node)[1] + channel_y_offset - MAIN_ORIGIN[1]
            paint(canvas, tip, (TIP_SIZE[0] / 2, center_y), (
                sample(tracks, "Size.w", frame, 12),
                sample(tracks, "Size.h", frame, 42),
            ), color(tracks, frame))
            slot = index * TIP_FRAMES + frame
            atlas.paste(fade_border(canvas), (
                slot % 72 * TIP_STRIDE[0] + 2, TIP_Y + slot // 72 * TIP_STRIDE[1] + 2))
    return atlas
