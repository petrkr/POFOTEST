import struct
import zlib

import pytest

from pofotest.mame.graphics import HEIGHT, WIDTH, Bitmap, compare, decode, from_ascii
from pofotest.mame.mame import Mame
from pofotest.mame.screen import GraphicsTimeout, Screen
from test_mame import ROMPATH, _have_pofo

STRIDE = WIDTH // 8


def _frame(*dots, msb_left=False):
    """1920 B display RAM with dark pixels at ``dots`` ((x, y), ...)."""
    d = bytearray(STRIDE * HEIGHT)
    for x, y in dots:
        d[y * STRIDE + x // 8] |= (0x80 >> (x % 8)) if msb_left else (1 << (x % 8))
    return bytes(d)


DOTS = [(0, 0), (7, 0), (8, 1), (15, 1), (239, 63), (100, 32)]


@pytest.mark.parametrize("msb_left", [False, True])
def test_decode_bit_order(msb_left):
    b = decode(_frame(*DOTS, msb_left=msb_left), msb_left=msb_left)
    assert (b.width, b.height) == (WIDTH, HEIGHT)
    assert sorted((x, y) for y in range(HEIGHT) for x in range(WIDTH)
                  if b.pixel(x, y)) == sorted(DOTS)


def test_decode_lsb_left_is_default():
    # byte 0x01: leftmost pixel in HD61830 RAM, rightmost of the byte in a B000 buffer
    d = bytes([0x01]) + bytes(STRIDE * HEIGHT - 1)
    assert decode(d).pixel(0, 0) and not decode(d).pixel(7, 0)
    assert decode(d, msb_left=True).pixel(7, 0) and not decode(d, msb_left=True).pixel(0, 0)


def test_decode_odd_width_and_short_data():
    b = decode(bytes([0xFF, 0x01, 0x00, 0x01]), width=9, height=2)
    assert b.to_ascii() == "#########\n........#"
    with pytest.raises(ValueError):
        decode(bytes(STRIDE * HEIGHT - 1))


def test_pixel_out_of_range():
    b = decode(_frame())
    for xy in ((-1, 0), (WIDTH, 0), (0, HEIGHT)):
        with pytest.raises(IndexError):
            b.pixel(*xy)


def test_ascii_roundtrip_and_crop():
    b = decode(_frame(*DOTS))
    assert from_ascii(b.to_ascii()) == b
    assert b.to_ascii((6, 0, 4, 2)) == ".#..\n..#."
    assert b.crop((6, 0, 4, 2)) == from_ascii(".#..\n..#.")
    with pytest.raises(ValueError):
        b.crop((WIDTH - 2, 0, 4, 1))


def test_from_ascii_whitespace_and_errors():
    assert from_ascii("""

        #.
        .#

    """) == Bitmap(2, 2, [1, 0, 0, 1])
    with pytest.raises(ValueError, match="length"):
        from_ascii("#.\n#")
    with pytest.raises(ValueError, match="unexpected"):
        from_ascii("#x")
    with pytest.raises(ValueError, match="empty"):
        from_ascii("\n  \n")


def test_compare():
    b = decode(_frame(*DOTS))
    assert compare(b, b) is None
    assert compare(b, ".#..\n..#.", region=(6, 0, 4, 2)) is None
    d = compare(b, ".#..\n....", region=(6, 0, 4, 2))
    assert d.startswith("1 pixel(s) differ (region origin 6,0):")
    assert d.splitlines()[-1] == "..#.  ....    X"
    assert compare(b, "##").startswith("size mismatch: got 240x64, expected 2x1")


def test_save_png(tmp_path):
    b = decode(_frame(*DOTS))
    p = tmp_path / "lcd.png"
    b.save_png(p)
    raw = p.read_bytes()
    assert raw[:8] == b"\x89PNG\r\n\x1a\n"
    assert struct.unpack(">IIBB", raw[16:26]) == (WIDTH, HEIGHT, 1, 0)
    n = struct.unpack(">I", raw[33:37])[0]
    rows = zlib.decompress(raw[41:41 + n])
    assert len(rows) == HEIGHT * (STRIDE + 1)
    # dark = black = 0 bit; row 0: filter byte, then (0,0) and (7,0) dark
    assert rows[0] == 0 and rows[1] == 0x7E
    assert rows[-1] == 0xFE                 # (239, 63)


class _FakeMame:
    """Display RAM that changes to ``later`` after ``after`` settle() calls."""

    class _Memory:
        def __init__(self, fm):
            self.fm = fm

        def vram(self, n):
            return (self.fm.later if self.fm.settled >= self.fm.after else self.fm.first)[:n]

    def __init__(self, first, later, after):
        self.first, self.later, self.after, self.settled = first, later, after, 0.0
        self.memory = self._Memory(self)

    def settle(self, s):
        self.settled += 1


def test_wait_graphics_polls_until_match():
    fm = _FakeMame(_frame(), _frame((6, 0), (8, 1)), after=3)
    sc = Screen(fm)
    b = sc.wait_graphics(".#..\n...#", region=(5, 0, 4, 2), timeout=1.0)
    assert fm.settled == 3 and b.pixel(6, 0)
    assert sc.wait_graphics(lambda b: b.pixel(8, 1)) == b
    assert sc.wait_graphics(decode(fm.later)) == b


def test_wait_graphics_timeout():
    fm = _FakeMame(_frame(), _frame(), after=0)
    with pytest.raises(GraphicsTimeout) as e:
        Screen(fm).wait_graphics("#", region=(0, 0, 1, 1), timeout=0.3, step=0.1)
    assert "1 pixel(s) differ" in str(e.value) and e.value.bitmap == decode(_frame())
    assert fm.settled == 3
    with pytest.raises(GraphicsTimeout, match="predicate"):
        Screen(fm).wait_graphics(lambda b: False, timeout=0.0)
    src = lambda: decode(_frame((0, 0), msb_left=True), msb_left=True)  # noqa: E731
    assert Screen(fm).wait_graphics("#", region=(0, 0, 1, 1), source=src, timeout=0.0)


@pytest.mark.skipif(not _have_pofo(), reason="MAME with pofo ROMs not found")
def test_lcd_graphics_reads_display_ram(tmp_path):
    frame = _frame(*DOTS)
    with Mame(rompath=ROMPATH, run_base=str(tmp_path / "run"), timeout=120) as m:
        m.settle(0.5)
        m.memory.write(0, frame, space="videoram", tag=":hd61830")
        assert m.memory.vram(len(frame)) == frame
        assert m.screen.lcd_graphics() == decode(frame)
        assert m.screen.wait_graphics(decode(frame), timeout=0.0) == decode(frame)
