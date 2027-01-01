"""1-bit LCD bitmaps: decode from display RAM, ASCII art, PNG, compare."""

import struct
import zlib

#: HD61830 graphics geometry
WIDTH, HEIGHT = 240, 64

DARK, LIGHT = "#", "."


class Bitmap:
    """Monochrome bitmap; ``pixels`` is a row-major list of bools (True = dark)."""

    def __init__(self, width, height, pixels):
        if len(pixels) != width * height:
            raise ValueError(f"{len(pixels)} pixels for {width}x{height}")
        self.width, self.height = width, height
        self.pixels = [bool(p) for p in pixels]

    def pixel(self, x, y) -> bool:
        """True if ``(x, y)`` is dark."""
        if not (0 <= x < self.width and 0 <= y < self.height):
            raise IndexError((x, y))
        return self.pixels[y * self.width + x]

    def crop(self, region) -> "Bitmap":
        """Sub-bitmap of ``region = (x, y, w, h)``."""
        x, y, w, h = region
        if x < 0 or y < 0 or w < 0 or h < 0 or x + w > self.width or y + h > self.height:
            raise ValueError(f"region {region} outside {self.width}x{self.height}")
        return Bitmap(w, h, [self.pixels[(y + r) * self.width + x + c]
                             for r in range(h) for c in range(w)])

    def to_ascii(self, region=None) -> str:
        """Rows of ``#`` (dark) / ``.`` (light); optional ``region = (x, y, w, h)``."""
        b = self.crop(region) if region else self
        return "\n".join("".join(DARK if b.pixels[r * b.width + c] else LIGHT
                                 for c in range(b.width)) for r in range(b.height))

    def save_png(self, path) -> None:
        """Write a 1-bit grayscale PNG (dark = black)."""
        stride = (self.width + 7) // 8
        raw = bytearray()
        for r in range(self.height):
            raw.append(0)  # filter: none
            row = bytearray(stride)
            for c in range(self.width):
                if not self.pixels[r * self.width + c]:
                    row[c >> 3] |= 0x80 >> (c & 7)
            raw += row

        def chunk(tag, data):
            return (struct.pack(">I", len(data)) + tag + data
                    + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

        with open(path, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n"
                    + chunk(b"IHDR", struct.pack(">IIBBBBB", self.width, self.height,
                                                 1, 0, 0, 0, 0))
                    + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
                    + chunk(b"IEND", b""))

    def __eq__(self, other):
        if not isinstance(other, Bitmap):
            return NotImplemented
        return (self.width, self.height, self.pixels) == (other.width, other.height,
                                                          other.pixels)

    def __repr__(self):
        return f"<Bitmap {self.width}x{self.height}>"

    def __str__(self):
        return self.to_ascii()


def decode(data: bytes, width=WIDTH, height=HEIGHT, msb_left=False) -> Bitmap:
    """Bitmap from packed 1-bit rows (stride ``ceil(width / 8)``, 1 = dark).

    :param msb_left: leftmost pixel of a byte is bit 7 (e.g. a RAM frame
        buffer); default False = bit 0 (HD61830 display RAM).
    """
    stride = (width + 7) // 8
    if len(data) < stride * height:
        raise ValueError(f"{len(data)} B < {stride * height} B for {width}x{height}")
    return Bitmap(width, height, [
        data[r * stride + (c >> 3)] & ((0x80 >> (c & 7)) if msb_left else (1 << (c & 7)))
        for r in range(height) for c in range(width)])


def from_ascii(text) -> Bitmap:
    """Bitmap from ASCII art (``#`` dark, ``.`` light).

    Leading/trailing blank lines and per-line surrounding whitespace are
    ignored; all rows must have equal length.
    """
    lines = [ln.strip() for ln in text.strip("\n").splitlines()]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    if not lines:
        raise ValueError("empty image")
    width = len(lines[0])
    pixels = []
    for i, ln in enumerate(lines):
        if len(ln) != width:
            raise ValueError(f"row {i}: length {len(ln)} != {width}")
        bad = set(ln) - {DARK, LIGHT}
        if bad:
            raise ValueError(f"row {i}: unexpected {''.join(sorted(bad))!r}")
        pixels += [ch == DARK for ch in ln]
    return Bitmap(width, len(lines), pixels)


def compare(bitmap, expected, region=None):
    """None if ``bitmap`` (or its ``region = (x, y, w, h)``) equals
    ``expected``, else a diff: got / expected / mismatches (``X``) side by side.

    :param expected: :class:`Bitmap` or ASCII art (see :func:`from_ascii`).
    """
    if isinstance(expected, str):
        expected = from_ascii(expected)
    got = bitmap.crop(region) if region else bitmap
    if (got.width, got.height) != (expected.width, expected.height):
        return (f"size mismatch: got {got.width}x{got.height}, "
                f"expected {expected.width}x{expected.height}")
    if got == expected:
        return None
    w = got.width
    g, e = got.to_ascii().splitlines(), expected.to_ascii().splitlines()
    n = 0
    lines = [f"{'got':<{w}}  {'expected':<{w}}  diff"]
    for r in range(got.height):
        d = "".join("X" if a != b else " " for a, b in zip(g[r], e[r]))
        n += d.count("X")
        lines.append(f"{g[r]}  {e[r]}  {d.rstrip()}")
    ox, oy = (region[0], region[1]) if region else (0, 0)
    return f"{n} pixel(s) differ (region origin {ox},{oy}):\n" + "\n".join(lines)
