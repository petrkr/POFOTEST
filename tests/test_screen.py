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
