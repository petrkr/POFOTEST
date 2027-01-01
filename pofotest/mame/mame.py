"""The :class:`Mame` object: one MAME ``pofo`` instance driven via ``server.lua``."""

import os
import subprocess

from pofotest.mame import _boot, process
from pofotest.mame._boot import check_card_id  # noqa: F401  (re-export)
from pofotest.mame.ctl import Ctl
from pofotest.mame.keys import Keys
from pofotest.mame.memory import Memory
from pofotest.mame.perf import Perf
from pofotest.mame.rom import Rom
from pofotest.mame.screen import Screen

_DEFAULTS = dict(mame=None, rompath=None, window=False,
                 nvram="fresh", card_a=None, exp=None, extra_args=(),
                 run_dir=None, run_base=None, timeout=240, hold=False,
                 cmd_timeout=30.0, ready_timeout=15.0)

#: default of :meth:`Mame.wait_idle`: max emulated seconds to wait for the
#: CPU to go idle (programs that poll the keyboard never halt)
IDLE_TIMEOUT = 4.0


class Mame:
    """A MAME instance: configuration first, :meth:`launch`/:meth:`attach` later.

    Use as a context manager (launches if not running, closes on exit).

    :param mame: binary (default ``$MAME`` or ``mame``).
    :param rompath: ROM path (default ``$MAME_ROMPATH``, else ``~/.mame/roms``;
        ``~/.mame/*.ini`` is never read).
    :param window: visible window instead of ``-video none``.
    :param nvram: ``"fresh"``, ``"keep"`` (reuse the run dir) or a path to
        copy NVRAM from.
    :param card_a: ``None`` (no card), ``"keep"``, ``"blank"``, ``"empty"``,
        image path or list of files (see :func:`pofotest.mame.process.prepare_nvram`).
    :param exp: expansion option (``"smartcable"``, ``"pofo_bridge"``, ...).
    :param run_dir: use this run directory; else a new one in ``run_base``
        (default ``./build/run``).
    :param timeout: wall-clock limit in seconds (Lua watchdog + kill);
        ``None`` = no limit (implied by ``hold``).
    :param hold: on close, wait for MAME to exit instead of exiting it.
    :param cmd_timeout: default timeout of one Lua command in seconds.
    :param ready_timeout: wall seconds to wait for the Lua server's first
        reply after start; MAME is killed if it runs but does not answer
        (UI warning screen, bad ROM set, ...).

    :attr keys: :class:`~pofotest.mame.keys.Keys`
    :attr screen: :class:`~pofotest.mame.screen.Screen`
    :attr memory: :class:`~pofotest.mame.memory.Memory`
    :attr rom: :class:`~pofotest.mame.rom.Rom`
    :attr ctl: internal :class:`~pofotest.mame.ctl.Ctl` (``None`` when not running)
    :attr run_dir: run directory (of the last launch/attach)
    :attr proc: ``subprocess.Popen`` (``None`` when attached or never launched)
    """

    def __init__(self, **config):
        unknown = set(config) - set(_DEFAULTS)
        if unknown:
            raise TypeError(f"unknown option(s): {', '.join(sorted(unknown))}")
        self.config = {**_DEFAULTS, **config}
        self.hold = self.config["hold"]
        self.ctl = None
        self.run_dir = None
        self.proc = None
        self._alive = None
        self._lock = None
        self._killer = None
        self.keys = Keys(self)
        self.screen = Screen(self)
        self.memory = Memory(self)
        self.perf = Perf(self)
        self.rom = Rom(self)

    # -- lifecycle -----------------------------------------------------------

    def launch(self, **overrides) -> "Mame":
        """Start MAME and connect. ``overrides`` replace config options for
        this launch only (e.g. ``nvram="keep"``). Returns ``self``."""
        if self.ctl is not None:
            raise RuntimeError("already running")
        unknown = set(overrides) - set(_DEFAULTS)
        if unknown:
            raise TypeError(f"unknown option(s): {', '.join(sorted(unknown))}")
        c = {**self.config, **overrides}
        if c["nvram"] == "keep" and c["run_dir"] is None:
            c["run_dir"] = self.run_dir     # relaunch in the previous run dir
        mame = c["mame"] or os.getenv("MAME", "mame")
        rompath = c["rompath"] or os.getenv("MAME_ROMPATH") or os.path.expanduser("~/.mame/roms")
        hold = c["hold"]
        timeout = None if hold else c["timeout"]
        s = process.start(mame=mame, rompath=rompath, window=c["window"],
                          nvram=c["nvram"], card_a=c["card_a"],
                          exp=c["exp"], extra_args=c["extra_args"],
                          run_dir=c["run_dir"], run_base=c["run_base"], timeout=timeout)
        self.run_dir, self.proc = s.run_dir, s.proc
        self._lock, self._killer, self.hold = s.lock, s.killer, hold
        try:
            self.ctl = Ctl(s.cmd_dir, c["cmd_timeout"],
                           alive=lambda: s.proc.poll() is None,
                           log_path=os.path.join(s.run_dir, "ctl.log"))
            try:
                self.ctl.wait_ready(c["ready_timeout"])
            except TimeoutError:
                if s.proc.poll() is None:
                    s.proc.kill()
                    s.proc.wait()
                    raise TimeoutError(
                        f"MAME is running but the Lua server does not answer within "
                        f"{c['ready_timeout']} s (UI warning screen? missing/bad ROM?)"
                    ) from None
                raise
            if timeout:
                self.ctl.run(f"h.watchdog({int(timeout)})")
        except BaseException as e:
            self.hold = False
            self.close()
            if isinstance(e, Exception):
                try:
                    with open(os.path.join(s.run_dir, "console.log")) as f:
                        tail = "".join(f.readlines()[-10:])
                except OSError:
                    tail = ""
                rc = s.proc.poll()
                raise RuntimeError(f"MAME failed to start: {e}"
                                   f"{f' (exit code {rc})' if rc is not None else ''}; "
                                   f"{s.run_dir}/console.log:\n{tail}") from e
            raise
        return self

    def attach(self, run_dir=None, cmd_timeout=None) -> "Mame":
        """Attach to a MAME started elsewhere (e.g. ``pofotest start``).
        Returns ``self``."""
        if self.ctl is not None:
            raise RuntimeError("already running")
        run_dir = run_dir or self.config["run_dir"]
        if run_dir is None:
            raise ValueError("attach needs run_dir")
        run_dir, cmd_dir, alive = process.attach_info(run_dir)
        self.ctl = Ctl(cmd_dir, cmd_timeout or self.config["cmd_timeout"], alive=alive,
                       log_path=os.path.join(run_dir, "ctl.log"))
        self.run_dir, self.proc, self._alive = run_dir, None, alive
        return self

    def close(self) -> None:
        """Owned: exit MAME (unless ``hold``: wait for the user to close
        it). Attached: just detach. No-op when not running."""
        p, ctl = self.proc, self.ctl
        try:
            if p:
                if self.hold:
                    p.wait()
                elif p.poll() is None:
                    try:
                        if ctl is None:
                            raise OSError
                        ctl.send("h.exit()")
                        p.wait(10)
                    except (OSError, subprocess.TimeoutExpired):
                        p.kill()
                        p.wait()
        finally:
            if self._killer:
                self._killer.cancel()
            if ctl:
                ctl.close()
            if self._lock:
                self._lock.close()
            self.ctl = self._lock = self._killer = self._alive = None

    def __enter__(self):
        if self.ctl is None:
            self.launch()
        return self

    def __exit__(self, *exc):
        self.close()

    def alive(self) -> bool:
        """True while connected and MAME is running."""
        if self.ctl is None:
            return False
        if self.proc:
            return self.proc.poll() is None
        return self._alive()

    def wait(self, timeout=None):
        """Block until MAME exits (owned instance only)."""
        if self.proc:
            return self.proc.wait(timeout)

    # -- commands ------------------------------------------------------------

    def _need(self):
        if self.ctl is None:
            raise RuntimeError("MAME not running (launch() or attach() first)")
        return self.ctl

    def lua(self, code, timeout=None) -> list:
        """Run a Lua chunk; returns the lines it printed."""
        return self._need().run(code, timeout)

    def eval(self, expr, timeout=None) -> str:
        """Evaluate a Lua expression; returns its ``tostring()`` value."""
        return self._need().eval(expr, timeout)

    def throttle(self, on=True, rate=None) -> None:
        """Emulation speed at run time. MAME always starts at real speed.

        :param on: True = real speed, False = as fast as possible.
        :param rate: speed factor while throttled (1.0 = real speed).
        """
        code = f"manager.machine.video.throttled = {'true' if on else 'false'}"
        if rate is not None:
            code += f"\nmanager.machine.video.throttle_rate = {float(rate)}"
        self.lua(code)

    def settle(self, seconds) -> None:
        """Wait in emulated time."""
        self._need().settle(seconds)

    def wait_idle(self, timeout=IDLE_TIMEOUT) -> bool:
        """Wait in emulated time until the CPU has stayed halted (``hlt``,
        e.g. the ROM's wait for a key) for 40 ms, at most ``timeout``
        emulated seconds.

        :returns: True if idle, False on timeout (programs that busy-poll,
            e.g. a port, never halt: wait for their effect instead, e.g.
            :meth:`~pofotest.mame.screen.Screen.wait`).
        """
        out = self.lua(f"print(h.wait_idle({float(timeout)}))", timeout=60.0)
        return out[-1:] == ["true"]

    def reset(self) -> None:
        """Machine soft reset (MAME API). The command server restarts and
        continues the command sequence; call :meth:`boot` afterwards."""
        self.lua("h.soft_reset()")

    def boot(self, *, language="e", date=None, time=None, card_id=None,
             timeout=30.0, trace=None):
        """Boot to an empty DOS prompt; returns the prompt's drive letter.

        :param language: key selecting the language on first boot.
        :param date: text typed at a DOS date prompt (None = Enter).
        :param time: text typed at a DOS time prompt (None = Enter).
        :param card_id: if given, a ``POFOTEST <id>`` line (AUTOEXEC.BAT of a
            :func:`pofotest.card.build_test_card` card) must be on screen;
            a different id raises (stale card image).
        :param timeout: emulated seconds per screen.
        :param trace: optional ``trace(step_name, rows)`` called per handled screen.
        """
        return _boot.clean(self, language=language, date=date, time=time,
                           card_id=card_id, timeout=timeout, trace=trace)
