"""Key injection stress test against a real MAME (opt-in, minutes).

``POFOTEST_STRESS=<emulated seconds>`` enables it (e.g. 300): types lines
with every typeable character at the DOS prompt until that much emulated
time has passed and checks each line on the screen before Esc. More than
256 s cross the 8040h timestamp wrap at least twice (the Shift drop).
"""

import os
import random

import pytest

from pofotest.mame.mame import Mame
from test_mame import ROMPATH, _have_pofo

SECONDS = float(os.getenv("POFOTEST_STRESS", "0"))

pytestmark = [
    pytest.mark.skipif(not SECONDS, reason="POFOTEST_STRESS=<emulated s> not set"),
    pytest.mark.skipif(not _have_pofo(), reason="MAME with pofo ROMs not found"),
]

#: characters with a key field ("x  X"); no field for * ' " _ and
#: "8  8" / "  `" are odd labels
PLAIN = "abcdefghijklmnopqrstuvwxyz0123456789,./;=[]\\-"
SHIFTED = "ABCDEFGHIJKLMNOPQRSTUVWXYZ!@#$%^&(),<>?:+{}|"
WIDTH = 36          # prompt "C>" + 36 = 38 < 40 columns, no wrap


def _line(rnd):
    chars = PLAIN + SHIFTED
    # alternate plain/shifted often: every Shift press/release is a change
    return "".join(rnd.choice(chars) for _ in range(WIDTH)).strip()


def _now(m):
    return float(m.eval("manager.machine.time:as_double()"))


def _typed(m):
    """Last non-empty screen row."""
    rows = [r.rstrip() for r in m.screen.read() if r.strip()]
    return rows[-1] if rows else ""


def test_typing_stress(tmp_path):
    rnd = random.Random(1)
    with Mame(rompath=ROMPATH, run_base=str(tmp_path / "run"),
              timeout=SECONDS + 600) as m:
        m.throttle(False)
        drive = m.boot()
        prompt = f"{drive.lower()}>"
        assert _typed(m).lower() == prompt
        end = _now(m) + SECONDS
        bad, n = [], 0
        while _now(m) < end:
            text = _line(rnd)
            m.keys.type_text(text)
            got = _typed(m)
            if got[len(prompt):] != text:
                bad.append((text, got))
            m.keys.press("backspace")
            if _typed(m)[len(prompt):] != text[:-1]:
                bad.append((text[:-1] + " <backspace>", _typed(m)))
            m.keys.combo("shift", "a")
            if _typed(m)[len(prompt):] != text[:-1] + "A":
                bad.append((text[:-1] + "A <combo>", _typed(m)))
            m.keys.press("esc", "enter")    # Esc: "\" and a new line, no prompt
            m.screen.wait_prompt(5.0)
            n += 1
        print(f"{n} lines, ~{n * (WIDTH + 3)} keys, {SECONDS} s emulated")
        assert not bad, f"{len(bad)} of {n} lines wrong:\n" + "\n".join(
            f"  typed {t!r}\n  got   {g!r}" for t, g in bad[:10])
