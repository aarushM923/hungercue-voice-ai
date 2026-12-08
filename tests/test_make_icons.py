"""The icon script writes real PNG files (checked by decoding one back)."""

import struct
import sys
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import make_icons  # noqa: E402


def test_small_icon_is_a_valid_png() -> None:
    data = make_icons.draw(16, radius=0.22, scale=1.0)
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    width, height = struct.unpack(">II", data[16:24])
    assert (width, height) == (16, 16)
    idat_len = struct.unpack(">I", data[33:37])[0]
    pixels = zlib.decompress(data[41:41 + idat_len])
    assert len(pixels) == 16 * (1 + 16 * 4)  # each row: filter byte + RGBA per pixel
    first_row = pixels[1:1 + 16 * 4]
    assert first_row[3] == 0  # rounded corner is transparent
    middle = pixels[8 * 65 + 1 + 8 * 4: 8 * 65 + 1 + 8 * 4 + 4]
    assert middle[3] == 255  # inside the icon is solid


def test_inside_bowl_centre_and_corner() -> None:
    assert make_icons.inside_bowl(0.5, 0.65, 1.0)  # middle of the bowl is white
    assert not make_icons.inside_bowl(0.05, 0.05, 1.0)  # corner is background
