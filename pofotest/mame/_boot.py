"""Boot to the DOS prompt, driven by what is on screen.

Handles the clean-NVRAM first boot (BIOS screen, language selection,
DOS date/time prompts when there is no AUTOEXEC.BAT) as well as a boot
with saved NVRAM. Every key is sent only after its screen is seen, and
the next screen is awaited before going on: no fixed delays.
"""

import re

from pofotest.mame.screen import prompt

# Card-less clean boot (verified, ROM 1.072): "Date: ... / New date
# (mm-dd-yy):" then "Time: ... / New time:".
_DATE = re.compile(r"new date", re.I)
_TIME = re.compile(r"new time", re.I)


def _row_re(rx):
    return lambda rows: any(rx.search(r) for r in rows)


def _answer(m, text):
    if text:
        m.keys.type_line(text)
    else:
        m.keys.press("enter")


def clean(m, *, language="e", date=None, time=None, card_id=None,
          timeout=30.0, trace=None):
    """Boot to an empty DOS prompt; returns the prompt's drive letter.
    See :meth:`pofotest.mame.mame.Mame.boot`."""
    steps = [
        ("bios", lambda r: r.has("BIOS:"), lambda: m.keys.press("enter")),
        ("language", lambda r: r.has("English"), lambda: m.keys.press(language)),
        ("date", _row_re(_DATE), lambda: _answer(m, date)),
        ("time", _row_re(_TIME), lambda: _answer(m, time)),
    ]
    done = set()
    while True:
        live = [s for s in steps if s[0] not in done]
        needles = [lambda r: prompt(r) is not None] + [s[1] for s in live]
        hit, rows = m.screen.wait_any(needles, timeout)
        if hit is needles[0]:
            break
        name, _, action = live[needles.index(hit) - 1]
        done.add(name)
        if trace:
            trace(name, rows)
        action()
        m.screen.wait_change(rows, timeout)
    if card_id is not None:
        check_card_id(rows, card_id)
    return prompt(rows)


def check_card_id(rows, card_id):
    ids = [r.split()[1] for r in rows if r.startswith("POFOTEST ") and len(r.split()) > 1]
    if not ids:
        raise RuntimeError(f"no 'POFOTEST <id>' line on screen:\n{rows.text()}")
    if ids[-1] != card_id:
        raise RuntimeError(f"card id mismatch: screen {ids[-1]!r}, expected "
                           f"{card_id!r} (stale card image?)")
