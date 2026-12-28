"""Draw original Living Room resources in the standardRelease overlay only."""

from functools import lru_cache
from math import hypot
from pathlib import Path
from struct import pack
import zlib


IVORY = (251, 249, 233)
SUN = (255, 187, 74)


def _chunk(kind, payload):
    return pack(">I", len(payload)) + kind + payload + pack(">I", zlib.crc32(kind + payload))


class _Canvas:
    """RGBA rasterizer for strokes with round joins, with one-pixel edge smoothing."""

    def __init__(self, width, height, rounded=False):
        self.w, self.h = width, height
        # A continuous diagonal gradient, also used behind adaptive icon masks.
        start, end = (10, 136, 132), (22, 34, 79)
        palette = [bytes(round(a + (b - a) * i / (width + height - 2))
                         for a, b in zip(start, end)) + b"\xff" for i in range(width + height)]
        self.rows = [bytearray(b"".join(palette[y:y + width])) for y in range(height)]
        if rounded:
            radius = width * 0.225
            for y in range(round(radius)):
                for x in range(round(radius)):
                    edge = radius + 0.5 - hypot(radius - x - 0.5, radius - y - 0.5)
                    alpha = round(255 * min(1, max(0, edge)))
                    for row in (self.rows[y], self.rows[-1 - y]):
                        row[x * 4 + 3] = row[-1 - x * 4] = alpha

    def stroke(self, points, thickness, color=IVORY):
        r = thickness / 2
        for (x, y), (u, v) in zip(points, points[1:]):
            dx, dy = u - x, v - y
            length2 = dx * dx + dy * dy or 1
            solid = bytes(color)
            left, right = max(0, int(min(x, u) - r)), min(self.w, int(max(x, u) + r) + 1)
            for j in range(max(0, int(min(y, v) - r)), min(self.h, int(max(y, v) + r) + 1)):
                row = self.rows[j]
                for i in range(left, right):
                    px, py = i + 0.5 - x, j + 0.5 - y
                    t = min(1, max(0, (px * dx + py * dy) / length2))
                    a = r + 0.5 - hypot(px - t * dx, py - t * dy)
                    if a >= 1:
                        row[i * 4:i * 4 + 3] = solid
                    elif a > 0:
                        for k, c in enumerate(color):
                            ix = i * 4 + k
                            row[ix] = round(row[ix] * (1 - a) + c * a)

    def png(self):
        header = pack(">IIBBBBB", self.w, self.h, 8, 6, 0, 0, 0)
        pixels = b"".join(b"\0" + row for row in self.rows)
        return (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header)
                + _chunk(b"IDAT", zlib.compress(pixels, 9)) + _chunk(b"IEND", b""))


def _mark(canvas, cx, cy, size):
    # Sunlight through a pitched roof, above a low sofa. Units are percent of size.
    def line(width, *points, color=IVORY):
        canvas.stroke([(cx + x * size / 100, cy + y * size / 100) for x, y in points],
                      width * size / 100, color)

    line(8, (-38, -8), (0, -36), (38, -8))
    line(20, (0, -8), (0, -8), color=SUN)
    line(8, (-32, 5), (-32, 22), (32, 22), (32, 5))
    line(8, (-18, 9), (18, 9))
    line(7, (-23, 22), (-23, 33))
    line(7, (23, 22), (23, 33))


# Hand-drawn monoline lettering so PNG generation needs no installed fonts.
_LETTERS = {
    "客": ["10,1 10,3", "2,6 2,3 18,3 18,6", "8,5 5,8", "7,6 15,6 12,9 8,11 2,13",
          "6,7 10,10 18,13", "5,19 5,13 15,13 15,19 5,19"],
    "厅": ["18,2 4,2 4,10 3,15 1,19", "7,8 18,8", "13,8 13,18 10,18"],
    "桌": ["10,1 10,5", "10,2 17,2", "4,5 16,5 16,11 4,11 4,5", "4,8 16,8",
          "2,14 18,14", "10,11 10,19", "9,14 6,17 2,19", "11,14 14,17 18,19"],
    "面": ["1,2 19,2", "10,2 8,6", "2,19 2,6 18,6 18,19 2,19", "7,6 7,19",
          "13,6 13,19", "7,10 13,10", "7,14 13,14"],
    "L": ["0,0 0,14 9,14"], "I": ["2,0 2,14"], "V": ["0,0 5,14 10,0"],
    "N": ["0,14 0,0 10,14 10,0"], "M": ["0,14 0,0 6,8 12,0 12,14"],
    "G": ["10,2 8,0 3,0 0,3 0,11 3,14 10,14 10,8 6,8"],
    "O": ["3,0 7,0 10,3 10,11 7,14 3,14 0,11 0,3 3,0"],
    "R": ["0,14 0,0 8,0 10,2 10,6 8,8 0,8", "5,8 10,14"],
}


def _banner(scale, chinese):
    canvas = _Canvas(320 * scale, 180 * scale)
    _mark(canvas, 76 * scale, 90 * scale, 108 * scale)

    def word(text, x, y, unit, width, spacing):
        for char in text:
            for line in _LETTERS[char]:
                points = [map(int, pair.split(",")) for pair in line.split()]
                canvas.stroke([((x + a * unit) * scale, (y + b * unit) * scale)
                               for a, b in points], width * scale)
            x += (spacing - (6 if char == "I" else 0)) * unit

    if chinese:
        word("客厅桌面", 141, 73, 1.7, 2.6, 22)
    else:
        word("LIVING", 151, 55, 1.95, 4.2, 15)
        word("ROOM", 151, 96, 2.3, 4.8, 15)
    return canvas.png()


@lru_cache(maxsize=8)
def _icon(size, adaptive=False):
    canvas = _Canvas(size, size, rounded=not adaptive)
    # Keep all artwork inside the 66/108 adaptive icon safe circle.
    _mark(canvas, size / 2, size / 2, size * (0.66 if adaptive else 0.90))
    return canvas.png()


def patch_branding(root: Path):
    """Overlay the independent build's names and bitmap resources without editing originals."""
    src = root / "app/src"
    base = src / "independent/res"
    target = src / "standardRelease"
    if not (base / "values/halo_brand.xml").is_file():
        raise ValueError("Expected independent TV branding resources")

    def write(name, data):
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    # Upstream also copies values-zh into this exact Hant configuration at preBuild.
    qualifiers = {p.parent.name for p in base.glob("values*/*identity.xml")}
    qualifiers.update({"values", "values-zh", "values-b+zh+Hant"})
    for folder in sorted(qualifiers):
        zh = folder.startswith(("values-zh", "values-b+zh"))
        app, guard = ("客厅桌面", "客厅桌面守护") if zh else ("Living Room", "Living Room Home Guard")
        xml = (f'<resources>\n    <string name="app_name">{app}</string>\n'
               f'    <string name="guard_name">{guard}</string>\n</resources>\n')
        write(f"res/{folder}/living_room.xml", xml.encode("utf-8"))
    for density, size in zip(("mdpi", "hdpi", "xhdpi", "xxhdpi", "xxxhdpi"), (48, 72, 96, 144, 192)):
        write(f"res/mipmap-{density}/ic_launcher.png", _icon(size))
    write("res/drawable-nodpi/halo_tv_icon.png", _icon(320))
    write("res/drawable-nodpi/halo_adaptive_safe.png", _icon(576, True))
    write("assets/web/logo.png", _icon(96))
    for density, scale in (("xhdpi", 2), ("xxhdpi", 3)):
        for locale in ("", "-zh"):
            write(f"res/drawable{locale}-{density}/banner.png", _banner(scale, bool(locale)))
