import shutil

import pytest

from pofotest import card

pytestmark = pytest.mark.skipif(not shutil.which("mformat"), reason="mtools missing")


def test_build_test_card(tmp_path):
    a = tmp_path / "A.COM"
    a.write_bytes(b"\xc3" * 10)
    img = str(tmp_path / "ccma_ram")
    cid = card.build_test_card(img, [str(a), (str(a), "B.COM")])
    assert (tmp_path / "ccma_ram").stat().st_size == 128 * 1024
    assert card.read_id(img) == cid and len(cid) == 8
    assert set(card.ls(img)) >= {"A.COM", "B.COM", "AUTOEXEC.BAT", "RUN.BAT"}
    assert card.get(img, "A.COM") == b"\xc3" * 10
    assert f"POFOTEST {cid}".encode() in card.get(img, "AUTOEXEC.BAT")


def test_card_id_matches_old_makefile(tmp_path):
    import hashlib
    fs = []
    for n, d in (("X", b"1"), ("Y", b"22")):
        p = tmp_path / n
        p.write_bytes(d)
        fs.append(str(p))
    assert card.card_id(fs) == hashlib.sha1(b"122").hexdigest()[:8]
