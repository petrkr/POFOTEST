"""Emulated-time measurements around any action.

::

    with m.perf.measure(watch=[("io", 0x8010, 0x8011)], profile=True) as r:
        m.keys.press("enter")
    r.idle, r.keys, r.writes, r.samples

The measurement runs in MAME in the background (a Lua coroutine of its
own), so the action may be any sequence of API calls. Times are emulated
seconds from the start of the measurement. Emulation also runs between
two commands, so the start of the action is not at 0: use
:attr:`Measurement.keys` as the reference for key latency.
"""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field

from pofotest.mame.ctl import lua_str


@dataclass
class Measurement:
    """Result of :meth:`Perf.measure`, filled in when the block ends."""

    #: why the measurement ended: ``"quiet"`` (wins if both hold), ``"idle"``
    #: or ``"timeout"``
    end: str = ""
    #: start of the final 40 ms the CPU stayed halted; None if the CPU was
    #: not idle at the end (programs that busy-poll never halt)
    idle: float | None = None
    #: key changes made by :class:`~pofotest.mame.keys.Keys`: ``(t, value)``,
    #: value 1 = press, 0 = release
    keys: list = field(default_factory=list)
    #: per ``watch`` range ``(first, last, count)``; ``(None, None, 0)``
    #: without writes
    writes: list = field(default_factory=list)
    #: ``{(cs, ip): samples}`` while the CPU ran (``profile``)
    samples: dict = field(default_factory=dict)
    #: ``[(t, cs, ip), ...]`` in time order (``timeline``)
    timeline: list = field(default_factory=list)

    @property
    def first_key(self) -> float | None:
        """Time of the first key change, None without keys."""
        return self.keys[0][0] if self.keys else None


class Perf:
    """Measurements of a :class:`~pofotest.mame.mame.Mame`."""

    def __init__(self, m):
        self.m = m

    @contextmanager
    def measure(self, watch=(), profile=False, timeline=False,
                period=0.0005, quiet=None, timeout=4.0):
        """Measure while the ``with`` block runs; at its end wait until the
        CPU stayed halted for 40 ms or, with ``quiet``, until nothing was
        written to a ``watch`` range for ``quiet`` seconds after at least one
        write (at most ``timeout`` emulated seconds).

        :param watch: ``(space, lo, hi)`` write taps on the CPU, e.g.
            ``[("io", 0x8010, 0x8011), ("program", 0xB0780, 0xB0FFF)]``.
        :param profile: sample CS:IP while the CPU is not halted.
        :param timeline: keep the samples in time order as well.
        :param period: sampling period in emulated seconds.
        :param quiet: end after this many emulated seconds without a
            watched write (programs that never halt, e.g. timer repaints).
        :param timeout: max emulated seconds to wait at the end.
        :yields: :class:`Measurement`.
        """
        w = ", ".join(f"{{{lua_str(sp)}, {int(lo)}, {int(hi)}}}" for sp, lo, hi in watch)
        b = lambda v: "true" if v else "false"  # noqa: E731
        self.m.lua(f"h.perf_start({{period = {float(period)}, profile = {b(profile)}, "
                   f"timeline = {b(timeline)}, watch = {{{w}}}}})")
        r = Measurement(writes=[(None, None, 0)] * len(watch))
        try:
            yield r
        except BaseException:
            try:
                self.m.lua("h.perf_stop(0)")
            except Exception:
                pass
            raise
        q = "nil" if quiet is None else float(quiet)
        out = self.m.lua(f"for _, l in ipairs(h.perf_stop({float(timeout)}, {q})) do "
                         f"print(l) end", timeout=60.0 + timeout)
        for line in out:
            f = line.split()
            tag = f[0] if f else ""
            if tag == "END":
                r.end = f[1]
            elif tag == "IDLE":
                r.idle = float(f[1]) if float(f[1]) >= 0 else None
            elif tag == "K":
                r.keys.append((float(f[1]), int(f[2])))
            elif tag == "W":
                n = int(f[4])
                r.writes[int(f[1]) - 1] = (float(f[2]), float(f[3]), n) if n else (None, None, 0)
            elif tag == "S":
                r.samples[(int(f[1]), int(f[2]))] = int(f[3])
            elif tag == "T":
                r.timeline.append((float(f[1]), int(f[2]), int(f[3])))
