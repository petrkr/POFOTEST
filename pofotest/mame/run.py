"""Run programs through ``RUN.BAT`` of a test card (BEGIN/END lines).

The program is run exactly as given: ``A``, ``A.EXE``, ``C:\\A.COM``.
"""

from pofotest.mame.screen import Rows, ScreenTimeout

class Runner:
    """:param m: :class:`~pofotest.mame.mame.Mame`.
    :param artifacts: optional :class:`pofotest.mame.artifacts.Artifacts`.
    :param drive: drive holding ``RUN.BAT``."""

    def __init__(self, m, artifacts=None, drive="A"):
        self.m = m
        self.artifacts = artifacts
        self.drive = drive
        self.name = None
        self._n = 0

    def ensure_prompt(self):
        """Back to an empty DOS prompt (a failed test may have left a
        program waiting for a key). Raises if it can't."""
        for ks in ([], ["esc", "enter"], ["esc", "esc", "enter", "enter"]):
            if ks:
                self.m.keys.press(*ks)
            try:
                return self.m.screen.wait_prompt(2.0)
            except ScreenTimeout:
                pass
        raise RuntimeError("no DOS prompt: machine state unknown")

    def start(self, name):
        """Start program ``name`` (as typed at the DOS prompt)."""
        self.name = name
        self.m.keys.type_line(f"{self.drive}:RUN {self.name}")

    def wait(self, needle, timeout=10.0) -> Rows:
        return self.m.screen.wait(needle, timeout)

    def key(self, *names):
        self.m.keys.press(*names)

    def snap(self, rows=None, label=None) -> Rows:
        """Screenshot + text + VRAM into the artifacts (if any)."""
        rows = rows or self.m.screen.read()
        if self.artifacts:
            self._n += 1
            self.artifacts.snap(rows, label or f"snap_{self._n}")
        return rows

    def finish(self, name=None, check_begin=True, timeout=15.0) -> Rows:
        """Wait for ``END <name>``; returns the rows between BEGIN and END
        (all rows above END if the program cleared the screen), stripped,
        with ``.raw``/``.all`` of the whole screen."""
        name = name or self.name
        rows = self.wait("END " + name, timeout)
        self.snap(rows, "final")
        # END may follow output that did not end with a newline
        end = max(i for i, r in enumerate(rows) if "END " + name in r)
        begin = next((i for i, r in enumerate(rows) if r.startswith("BEGIN " + name)), None)
        if check_begin and begin is None:
            raise AssertionError(f"BEGIN {name} not on screen:\n{rows.text()}")
        lines = list(rows[(begin + 1) if begin is not None else 0:end])
        tail = rows[end][:rows[end].rfind("END " + name)].rstrip()
        if tail:
            lines.append(tail)
        body = Rows(r.rstrip() for r in lines)
        body.raw, body.all = rows.raw, tuple(rows)
        return body

    def run(self, name, check_begin=True, timeout=15.0) -> Rows:
        self.start(name)
        return self.finish(name, check_begin, timeout)
