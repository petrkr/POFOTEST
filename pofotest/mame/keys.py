"""Keyboard input.

Key names: aliases below, a single character (``"e"``, ``"1"``; the key
itself, unshifted - use ``combo("shift", "e")`` for ``E``), or an exact
MAME ioport field name (pofo.cpp matrix, e.g. ``"e  E"``).
"""

from pofotest.mame.ctl import lua_str

ALIASES = {
    "enter": "Enter", "esc": "Esc", "space": "Space", "backspace": "Backspace",
    "tab": "Tab", "atari": "Atari", "fn": "Fn", "alt": "Alt", "ctrl": "Ctrl",
    "shift": "Left Shift", "lshift": "Left Shift", "rshift": "Right Shift",
    "del": "Del Ins", "ins": "Del Ins", "lock": "Lock",
    "up": "↑", "down": "↓", "left": "←", "right": "→",
}

HOLD, GAP = 0.05, 0.1


def _name(k):
    return lua_str(ALIASES.get(k.lower(), k) if len(k) > 1 else k)


class Keys:
    """Keyboard of a :class:`~pofotest.mame.mame.Mame`."""

    def __init__(self, m):
        self.m = m

    def press(self, *names, hold=HOLD, gap=GAP) -> None:
        """Tap keys one after another: ``press("down", "down", "enter")``."""
        self.m.lua("\n".join(f"h.press({_name(n)}, {hold}, {gap})" for n in names))

    def combo(self, *names, hold=HOLD, gap=GAP) -> None:
        """Hold all but the last key, tap the last: ``combo("atari", "s")``."""
        *mods, key = names
        self.m.lua(f"h.combo({{{', '.join(_name(x) for x in mods)}}}, "
                   f"{_name(key)}, {hold}, {gap})")

    def type_text(self, text, timeout=60.0) -> None:
        """Type via MAME natural keyboard (slow, ~0.1 s/char; no ``_``)."""
        self.m.lua(f"h.type_text({lua_str(text)})", timeout=timeout)

    def type_line(self, text, timeout=60.0) -> None:
        self.type_text(text + "\n", timeout)

    def release_all(self) -> None:
        self.m.lua("h.release_all()")
