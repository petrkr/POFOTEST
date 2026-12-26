"""Smoke tests against a real MAME (headless; skipped without MAME/ROMs).

Each test launches its own instance (one at a time).
"""

import os
import shutil
import subprocess

import pytest

from pofotest import card
from pofotest.mame.mame import Mame
from pofotest.mame.run import Runner

MAME = os.getenv("MAME", "mame")
ROMPATH = os.getenv("MAME_ROMPATH", os.path.expanduser("~/.mame/roms"))


def _have_pofo():
    if not shutil.which(MAME):
        return False
    r = subprocess.run([MAME, "-verifyroms", "pofo", "-rompath", ROMPATH],
                       capture_output=True, text=True)
    return "romset pofo is good" in r.stdout or "romset pofo is best available" in r.stdout


pytestmark = pytest.mark.skipif(not _have_pofo(), reason="MAME with pofo ROMs not found")


def test_clean_boot_with_test_card(tmp_path):
    img = str(tmp_path / "ccma_ram")
    com = tmp_path / "HI.COM"
    # mov ah,9; mov dx,0108h; int 21h; ret; "HI THERE$"
    com.write_bytes(bytes.fromhex("B409BA0801CD21C3") + b"HI THERE$")
    cid = card.build_test_card(img, [str(com)])
    with Mame(rompath=ROMPATH, card_a=img, run_base=str(tmp_path / "run"),
              timeout=120) as m:
        assert m.boot(card_id=cid) == "A"
        body = Runner(m).run("HI")
        assert "HI THERE" in body, body
        m.keys.press("esc")
        assert len(m.memory.vram()) == 320
        m.memory.screenshot(str(tmp_path / "shot.png"))
    assert (tmp_path / "shot.png").stat().st_size > 0


def test_clean_boot_without_card(tmp_path):
    with Mame(rompath=ROMPATH, card_a=None, run_base=str(tmp_path / "run"),
              timeout=120) as m:
        drive = m.boot()
        assert drive == "C", m.screen.read().text()
