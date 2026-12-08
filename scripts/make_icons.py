"""Draw the web app's home-screen icons (a white bowl on HungerCue green).

Uses only the standard library: a PNG file is a small header plus rows of
pixels compressed with zlib, so we can write one without an image library.
Run once; the PNGs are committed in hungercue/app/static/.

    .venv/bin/python scripts/make_icons.py
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "hungercue" / "app" / "static"
GREEN = (31, 122, 77)
WHITE = (255, 255, 255)
SAMPLES = 3  # 3x3 samples per pixel smooths the edges (anti-aliasing)


def inside_bowl(x: float, y: float, scale: float) -> bool:
    """Is the point (0..1 coordinates) part of the white drawing?

    `scale` shrinks the drawing toward the centre; maskable icons need their
    content inside the middle 80% because phones may crop them to a circle.
    """
    x, y = 0.5 + (x - 0.5) / scale, 0.5 + (y - 0.5) / scale
    rim = 0.20 <= x <= 0.80 and 0.50 <= y <= 0.555
    bowl = y >= 0.52 and (x - 0.5) ** 2 + (y - 0.52) ** 2 <= 0.28**2
    base = 0.40 <= x <= 0.60 and 0.80 <= y <= 0.84
    steam = any((x - cx) ** 2 + (y - cy) ** 2 <= 0.045**2 for cx, cy in ((0.40, 0.36), (0.5, 0.28), (0.60, 0.36)))
    return rim or bowl or base or steam


def inside_background(x: float, y: float, radius: float) -> bool:
    """A square with rounded corners (radius 0 = plain square)."""
    cx = min(max(x, radius), 1 - radius)
    cy = min(max(y, radius), 1 - radius)
    return (x - cx) ** 2 + (y - cy) ** 2 <= radius**2


def draw(size: int, radius: float, scale: float) -> bytes:
    rows = []
    for py in range(size):
        row = bytearray([0])  # each PNG row starts with a filter byte (0 = none)
        for px in range(size):
            bg = fg = 0
            for sy in range(SAMPLES):
                for sx in range(SAMPLES):
                    x, y = (px + (sx + 0.5) / SAMPLES) / size, (py + (sy + 0.5) / SAMPLES) / size
                    if inside_background(x, y, radius):
                        bg += 1
                        fg += inside_bowl(x, y, scale)
            n = SAMPLES * SAMPLES
            if bg == 0:
                row += bytes(4)  # transparent corner
                continue
            mix = fg / bg  # share of white inside the background
            rgb = [round(g + (w - g) * mix) for g, w in zip(GREEN, WHITE)]
            row += bytes([*rgb, round(255 * bg / n)])
        rows.append(bytes(row))
    return png(size, b"".join(rows))


def png(size: int, raw: bytes) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)  # 8-bit RGBA
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def main() -> None:
    # iPhones round the corners themselves and show transparency as black, so
    # their icon (180) is a full square. Maskable: full square, drawing shrunk to 80%.
    for name, size, radius, scale in (("icon-180.png", 180, 0.0, 1.0), ("icon-192.png", 192, 0.22, 1.0),
                                      ("icon-512.png", 512, 0.22, 1.0), ("icon-maskable-512.png", 512, 0.0, 0.8)):
        (OUT / name).write_bytes(draw(size, radius, scale))
        print("wrote", OUT / name)


if __name__ == "__main__":
    main()
