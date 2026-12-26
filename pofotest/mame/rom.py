"""Actions in the Portfolio's built-in ROM software (keyboard only).

Each step waits for the screen to change instead of a fixed delay.
"""

from pofotest.mame.screen import prompt


class Rom:
    """ROM UI of a :class:`~pofotest.mame.mame.Mame`."""

    def __init__(self, m):
        self.m = m

    def _step(self, fn, timeout=5.0):
        before = self.m.screen.read()
        fn()
        return self.m.screen.wait_change(before, timeout)

    def fileserver_start(self, timeout=5.0):
        """Atari+S (setup) -> 5x Down, Enter (File transfer) -> 2x Down,
        Enter (Server). Leaves the ROM waiting for a connection."""
        k = self.m.keys
        self._step(lambda: k.combo("atari", "s"), timeout)
        k.press(*["down"] * 5)
        self._step(lambda: k.press("enter"), timeout)
        k.press(*["down"] * 2)
        return self._step(lambda: k.press("enter"), timeout)

    def fileserver_exit(self, timeout=5.0):
        """Esc until the DOS prompt is back; returns the drive letter."""
        for _ in range(4):
            self.m.keys.press("esc")
            p = prompt(self.m.screen.read())
            if p:
                return p
        return self.m.screen.wait_prompt(timeout)

    def format_drive(self, drive="A", timeout=30.0):
        """FORMAT <drive>: answering Enter to the insert prompt and N to
        "format another". The two answer prompts are not matched by text
        (unverified), only by screen change."""
        k, s = self.m.keys, self.m.screen
        k.type_line(f"format {drive.lower()}:")
        self._step(lambda: k.press("enter"), timeout)
        rows = s.wait_any([lambda r: "?" in r.text() or prompt(r)], timeout)[1]
        if not prompt(rows):
            k.type_line("n")
        return s.wait_prompt(timeout)
