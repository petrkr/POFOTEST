"""The 40x8 text screen, read from HD61830 VRAM."""

import time

from pofotest.mame.graphics import HEIGHT, WIDTH, Bitmap, compare, decode

COLS, ROWS = 40, 8

#: ROM box-drawing codes (CP437): top-left, top-right, bottom-left,
#: bottom-right, horizontal, vertical
SINGLE = (0xDA, 0xBF, 0xC0, 0xD9, 0xC4, 0xB3)
DOUBLE = (0xC9, 0xBB, 0xC8, 0xBC, 0xCD, 0xBA)


class ScreenTimeout(TimeoutError):
    """Expected text did not appear; ``.rows`` is the last screen."""

    def __init__(self, msg, rows):
        super().__init__(f"{msg}\n" + "\n".join(f"|{r}|" for r in rows))
        self.rows = rows


class GraphicsTimeout(TimeoutError):
    """Expected image did not appear; ``.bitmap`` is the last image, the
    message holds the :func:`~pofotest.mame.graphics.compare` diff."""

    def __init__(self, msg, bitmap):
        super().__init__(msg)
        self.bitmap = bitmap


class Rows(list):
    """8 text rows (str, 40 chars, non-printables as space).

    :attr raw: the 320 VRAM bytes.
    """

    raw = b""

    @classmethod
    def from_vram(cls, data: bytes) -> "Rows":
        rows = cls("".join(chr(b) if 32 <= b < 127 else " "
                           for b in data[r * COLS:(r + 1) * COLS]) for r in range(ROWS))
        rows.raw = bytes(data)
        return rows

    def raw_row(self, r) -> bytes:
        return self.raw[r * COLS:(r + 1) * COLS]

    def has(self, needle) -> bool:
        return any(needle in r for r in self)

    def find(self, needle):
        """(row, col) of the first occurrence, or None."""
        for i, r in enumerate(self):
            c = r.find(needle)
            if c >= 0:
                return i, c
        return None

    def box_extent(self, row, col):
        """Bottom-right ``(row, col)`` of the single or double box whose
        top-left corner is at ``(row, col)``, or None if there is none.

        Checks the four corners and the left edge only.
        """
        for tl, tr, bl, br, _, v in (SINGLE, DOUBLE):
            if self.raw_row(row)[col] != tl:
                continue
            c = col + 1
            while c < COLS and self.raw_row(row)[c] != tr:
                c += 1
            if c >= COLS:
                return None
            r = row + 1
            while r < ROWS and self.raw_row(r)[col] == v:
                r += 1
            if r < ROWS and self.raw_row(r)[col] == bl and self.raw_row(r)[c] == br:
                return (r, c)
        return None

    def text(self) -> str:
        return "\n".join(r.rstrip() for r in self)


def prompt(rows):
    """Drive letter of a DOS prompt (``"A>"``/``"c>"``) on the last
    non-empty row, or None."""
    for r in reversed(rows):
        s = r.rstrip()
        if s:
            if len(s) == 2 and s[0].isalpha() and s[1] == ">":
                return s[0].upper()
            return None
    return None


class Screen:
    """Screen of a :class:`~pofotest.mame.mame.Mame`; ``print(screen)`` draws a box."""

    def __init__(self, m):
        self.m = m

    def read(self) -> Rows:
        return Rows.from_vram(self.m.memory.vram(COLS * ROWS))

    def lcd_graphics(self) -> Bitmap:
        """240x64 graphics-mode LCD from HD61830 display RAM.

        Assumes display start address 0 (start registers are not read).
        """
        return decode(self.m.memory.vram(WIDTH * HEIGHT // 8))

    def __repr__(self):
        return str(self)

    def __str__(self):
        edge = "+" + "-" * COLS + "+"
        return "\n".join([edge, *(f"|{r}|" for r in self.read()), edge])

    def wait_any(self, needles, timeout=10.0, step=0.1, emulated=True):
        """Poll until one of ``needles`` (str or callable(rows)) matches.

        Returns ``(needle, rows)``. ``timeout`` counts emulated seconds
        (``emulated=True``, the waits run inside MAME) or wall seconds.
        """
        waited = 0.0
        t_end = time.monotonic() + timeout
        while True:
            rows = self.read()
            for n in needles:
                if (n(rows) if callable(n) else rows.has(n)):
                    return n, rows
            if (waited >= timeout) if emulated else (time.monotonic() >= t_end):
                raise ScreenTimeout(f"none of {needles!r} on screen", rows)
            if emulated:
                self.m.settle(step)
                waited += step
            else:
                time.sleep(step)

    def wait_graphics(self, expected, region=None, timeout=10.0, step=0.1,
                      source=None) -> Bitmap:
        """Poll in emulated time until the image matches; independent of
        HALT (works with programs that never halt). Returns the image.

        :param expected: :class:`~pofotest.mame.graphics.Bitmap`, ASCII art
            (see :func:`~pofotest.mame.graphics.from_ascii`) or
            ``callable(bitmap) -> bool``.
        :param region: ``(x, y, w, h)`` compared with a Bitmap/ASCII
            ``expected`` (a callable gets the whole image).
        :param source: ``callable() -> Bitmap``, default
            :meth:`lcd_graphics`; e.g. a program's own frame buffer:
            ``lambda: decode(m.memory.read_seg(0xB000, 0, 1920), msb_left=True)``.
        :raises GraphicsTimeout: after ``timeout`` emulated seconds.
        """
        source = source or self.lcd_graphics
        waited = 0.0
        while True:
            b = source()
            if callable(expected):
                if expected(b):
                    return b
                diff = "predicate still false"
            else:
                diff = compare(b, expected, region)
                if diff is None:
                    return b
            if waited >= timeout:
                raise GraphicsTimeout(f"image not reached in {timeout} s: {diff}", b)
            self.m.settle(step)
            waited += step

    def wait(self, needle, timeout=10.0, step=0.1) -> Rows:
        """Wait until ``needle`` is on screen; returns the screen."""
        return self.wait_any([needle], timeout, step)[1]

    def wait_gone(self, needle, timeout=10.0, step=0.1) -> Rows:
        """Wait until ``needle`` is no longer on screen."""
        return self.wait_any([lambda r: not r.has(needle)], timeout, step)[1]

    def wait_prompt(self, timeout=10.0, step=0.1) -> str:
        """Wait for an empty DOS prompt; returns the drive letter."""
        _, rows = self.wait_any([lambda r: prompt(r) is not None], timeout, step)
        return prompt(rows)

    def wait_change(self, before, timeout=5.0, step=0.05) -> Rows:
        """Wait until the screen differs from ``before`` (Rows)."""
        return self.wait_any([lambda r: r.raw != before.raw], timeout, step)[1]
