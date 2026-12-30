"""hexplan's icon, drawn in code (no image files to ship): a hexagon with a check-like path inside it."""

from __future__ import annotations

import math

BG = (21, 23, 28, 255)
EDGE = (74, 222, 128, 255)       # the panel's "pick" green
MARK = (229, 231, 235, 255)


def image(size: int = 256):
    from PIL import Image, ImageDraw

    scale = 4                          # draw large, then shrink: smooth edges without antialiasing support
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c, r = s / 2, s * 0.46
    hexagon = [(c + r * math.cos(math.radians(60 * i - 90)), c + r * math.sin(math.radians(60 * i - 90)))
               for i in range(6)]
    d.polygon(hexagon, fill=BG)
    d.line(hexagon + [hexagon[0]], fill=EDGE, width=int(s * 0.055), joint="curve")
    w = int(s * 0.07)
    d.line([(s * 0.32, s * 0.52), (s * 0.45, s * 0.65), (s * 0.70, s * 0.37)], fill=MARK, width=w, joint="curve")
    return img.resize((size, size), Image.LANCZOS)


def save_ico(path) -> None:
    img = image(256)
    img.save(path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
