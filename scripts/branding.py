"""Overlay independent artwork while inheriting all localized upstream names."""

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


def _banner(scale):
    # Use a text-free mark. Android supplies the original localized label.
    canvas = _Canvas(320 * scale, 180 * scale)
    _mark(canvas, 160 * scale, 90 * scale, 132 * scale)
    return canvas.png()


@lru_cache(maxsize=8)
def _icon(size, adaptive=False):
    canvas = _Canvas(size, size, rounded=not adaptive)
    # Keep all artwork inside the 66/108 adaptive icon safe circle.
    _mark(canvas, size / 2, size / 2, size * (0.66 if adaptive else 0.90))
    return canvas.png()


def patch_branding(root: Path):
    """Add only bitmap resources. Leave app_name and guard_name untouched."""
    src = root / "app/src"
    base = src / "independent/res"
    target = src / "standardRelease"
    if not (base / "values/halo_brand.xml").is_file():
        raise ValueError("Expected independent TV branding resources")

    def write(name, data):
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    for density, size in zip(("mdpi", "hdpi", "xhdpi", "xxhdpi", "xxxhdpi"), (48, 72, 96, 144, 192)):
        write(f"res/mipmap-{density}/ic_launcher.png", _icon(size))
    write("res/drawable-nodpi/halo_tv_icon.png", _icon(320))
    write("res/drawable-nodpi/halo_adaptive_safe.png", _icon(576, True))
    write("assets/web/logo.png", _icon(96))
    for density, scale in (("xhdpi", 2), ("xxhdpi", 3)):
        write(f"res/drawable-{density}/banner.png", _banner(scale))
