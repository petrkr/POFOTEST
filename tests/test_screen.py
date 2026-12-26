from pofotest.mame.screen import Rows, prompt


def vram(lines):
    data = bytearray(b" " * 320)
    for i, l in enumerate(lines):
        data[i * 40:i * 40 + len(l)] = l.encode()
    return bytes(data)


def test_rows():
    r = Rows.from_vram(vram(["hello", "", "A>"]))
    assert r[0].rstrip() == "hello" and len(r[0]) == 40
    assert r.find("ll") == (0, 2)
    assert prompt(r) == "A"


def test_prompt_not_empty_line():
    assert prompt(Rows.from_vram(vram(["A>dir"]))) is None
    assert prompt(Rows.from_vram(vram(["c>"]))) == "C"


def test_box_extent():
    from pofotest.mame.screen import DOUBLE, SINGLE
    data = bytearray(b" " * 320)

    def box(style, r0, c0, r1, c1):
        tl, tr, bl, br, h, v = style
        data[r0 * 40 + c0], data[r0 * 40 + c1] = tl, tr
        data[r1 * 40 + c0], data[r1 * 40 + c1] = bl, br
        for c in range(c0 + 1, c1):
            data[r0 * 40 + c] = data[r1 * 40 + c] = h
        for r in range(r0 + 1, r1):
            data[r * 40 + c0] = data[r * 40 + c1] = v

    box(SINGLE, 1, 2, 4, 10)
    box(DOUBLE, 0, 20, 7, 39)
    rows = Rows.from_vram(bytes(data))
    assert rows.box_extent(1, 2) == (4, 10)
    assert rows.box_extent(0, 20) == (7, 39)
    assert rows.box_extent(0, 0) is None
