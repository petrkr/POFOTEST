"""Keyboard input.

Key names: aliases below, a single character (``"e"``, ``"1"``; the key
itself, unshifted - use ``combo("shift", "e")`` for ``E``), or an exact
MAME ioport field name (pofo.cpp matrix, e.g. ``"e  E"``).

Key changes are paced by the machine state, not by fixed waits (Lua side:
``lua/helpers.lua``). Findings about the Portfolio keyboard in MAME:

* The ASIC scans the matrix at 600 Hz (one row per tick), latches one
  change (make: ``row*8+col``, break: ``0x80|...``) and raises the keyboard
  IRQ (``pofo_asic.cpp``). A change made before the ROM read the latch at
  8000h overwrites the previous one (MAME's natural keyboard releases
  Shift and presses the next key together: ``.`` typed as ``>``). Every
  change therefore waits until the ROM read its make or break at 8000h.
* The handler reads an 8-bit timestamp at 8040h (2 Hz, wraps every
  128 s). A Shift press whose handler run sees FFh followed by the key
  whose run sees 00h loses the Shift (``:`` typed as ``;``, about one
  shifted key in 1000..3000). Modifiers that got FFh are released and
  pressed again after the wrap.
* Programs need time to react to a key (POFOWIN: ~0.4 s to repaint a
  form), the ROM key buffer holds 15 keys. :meth:`Keys.press`,
  :meth:`Keys.combo` and every character of :meth:`Keys.type_text` return
  only once the CPU sits in ``hlt`` (the ROM's wait for a key) again, see
  :meth:`~pofotest.mame.mame.Mame.wait_idle`.
"""

from pofotest.mame.ctl import lua_str

ALIASES = {
    "enter": "Enter", "esc": "Esc", "space": "Space", "backspace": "Backspace",
    "tab": "Tab", "atari": "Atari", "fn": "Fn", "alt": "Alt", "ctrl": "Ctrl",
    "shift": "Left Shift", "lshift": "Left Shift", "rshift": "Right Shift",
    "del": "Del Ins", "ins": "Del Ins", "lock": "Lock",
    "up": "↑", "down": "↓", "left": "←", "right": "→",
}

def _key(name):
    return lua_str(ALIASES.get(name.lower(), name) if len(name) > 1 else name)


class Keys:
    """Keyboard of a :class:`~pofotest.mame.mame.Mame`."""

    def __init__(self, m):
        self.m = m

    def press(self, *names) -> None:
        """Tap keys one after another: ``press("down", "down", "enter")``.

        Each change waits for the ROM's acknowledge, each key for
        :meth:`~pofotest.mame.mame.Mame.wait_idle`.
        """
        for n in names:
            self.m.lua(f"h.press({_key(n)})")
            self.m.wait_idle()

    def combo(self, *names) -> None:
        """Hold all but the last key, tap the last: ``combo("atari", "s")``."""
        *mods, key = names
        self.m.lua(f"h.combo({{{', '.join(_key(x) for x in mods)}}}, {_key(key)})")
        self.m.wait_idle()

    def type_text(self, text, timeout=60.0) -> None:
        """Type ``text`` key by key (Shift for shifted characters), waiting
        for the CPU to go idle after each character.

        :param timeout: wall-clock limit of the whole text in seconds.
        """
        self.m.lua(f"h.type_text({lua_str(text)})", timeout=timeout)
        self.m.wait_idle()

    def type_line(self, text, timeout=60.0) -> None:
        """:meth:`type_text` followed by Enter."""
        self.type_text(text + "\n", timeout)

    def release_all(self) -> None:
        self.m.lua("h.release_all()")
