"""Lua command channel to a MAME running ``lua/server.lua``.

The client writes ``cmd_<n>.lua`` (tmp + rename) into the command
directory and tails ``out`` for a per-command completion marker. Errors
raised inside a chunk are reported back and raised as :class:`LuaError`.
"""

import fcntl
import os
import threading
import time
import uuid


#: prefix of error lines (server.lua uses the same)
ERROR = "MAMECTL_ERROR: "


class LuaError(RuntimeError):
    """A Lua chunk failed inside MAME."""


class MameGone(RuntimeError):
    """MAME exited while a command was pending."""


def lua_str(s: str) -> str:
    """Python str -> Lua string literal."""
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


class Ctl:
    """One client of the command server.

    :param cmd_dir: the server's ``$MAMECTL_DIR``.
    :param timeout: default per-command timeout in seconds.
    :param alive: optional callable; returns False once MAME has exited
        (lets a pending command fail fast instead of timing out).
    :param log_path: optional file receiving every sent chunk and reply line.
    """

    def __init__(self, cmd_dir, timeout=30.0, alive=None, log_path=None):
        self.dir = cmd_dir
        self.timeout = timeout
        self._alive = alive or (lambda: True)
        self._log = open(log_path, "a", buffering=1) if log_path else None
        # one client per server
        self._lock = open(os.path.join(cmd_dir, "client.lock"), "w")
        try:
            fcntl.flock(self._lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise RuntimeError(f"another client is attached to {cmd_dir}") from None
        out = os.path.join(cmd_dir, "out")
        open(out, "ab").close()
        self._out = open(out, "rb")
        self._out.seek(0, os.SEEK_END)
        self._buf = b""
        self._seq = self._read_next() - 1
        self._mutex = threading.Lock()

    # -- transport ---------------------------------------------------------

    def _read_next(self) -> int:
        try:
            with open(os.path.join(self.dir, "next")) as f:
                return int(f.read().strip() or 1)
        except (OSError, ValueError):
            return 1

    def _write(self, code: str) -> None:
        if self._log:
            self._log.write(f"{time.monotonic():.3f} > {code!r}\n")
        self._seq += 1
        tmp = os.path.join(self.dir, "cmd.tmp")
        with open(tmp, "w") as f:
            f.write(code)
        os.rename(tmp, os.path.join(self.dir, f"cmd_{self._seq}.lua"))

    def _lines(self, deadline):
        while True:
            chunk = self._out.read()
            if chunk:
                self._buf += chunk
            while b"\n" in self._buf:
                line, self._buf = self._buf.split(b"\n", 1)
                line = line.decode("utf-8", "replace")
                if self._log:
                    self._log.write(f"{time.monotonic():.3f} < {line!r}\n")
                yield line
            if time.monotonic() > deadline:
                return
            if not self._alive():
                raise MameGone("MAME exited")
            time.sleep(0.005)

    def wait_ready(self, timeout=60.0) -> None:
        """Wait for the server's ``MAMECTL_READY`` line (fresh launch)."""
        for line in self._lines(time.monotonic() + timeout):
            if line.startswith("MAMECTL_READY"):
                return
        raise TimeoutError("MAME command server did not start")

    # -- API -----------------------------------------------------------------

    def run(self, code: str, timeout=None) -> list:
        """Run a Lua chunk; returns the lines it printed."""
        marker = f"MAMECTL_DONE:{uuid.uuid4().hex}"
        # code starts on line 1 so Lua error line numbers match
        wrapped = (f"local __ok, __e = pcall(function() {code}\nend)\n"
                   f"if not __ok then print({lua_str(ERROR)} .. tostring(__e)) end\n"
                   f"print({lua_str(marker)})\n")
        with self._mutex:
            self._write(wrapped)
            got = []
            deadline = time.monotonic() + (timeout or self.timeout)
            for line in self._lines(deadline):
                if line == marker:
                    errs = [l for l in got if l.startswith(ERROR)]
                    if errs:
                        raise LuaError(errs[-1][len(ERROR):] + f"\n--- chunk:\n{code}")
                    return got
                got.append(line)
        raise TimeoutError(f"MAME did not finish: {code!r}")

    def eval(self, expr: str, timeout=None) -> str:
        """Evaluate a Lua expression; returns its tostring() value."""
        lines = self.run(f"print(tostring({expr}))", timeout)
        if not lines:
            raise LuaError(f"no value for {expr!r}")
        return lines[-1]

    def send(self, code: str) -> None:
        """Fire and forget (for chunks after which MAME may not answer)."""
        with self._mutex:
            self._write(code)

    def settle(self, seconds: float) -> None:
        """Wait in emulated time."""
        self.run(f"emu.wait({seconds})", timeout=self.timeout + seconds)

    def close(self) -> None:
        for f in (self._out, self._lock, self._log):
            if f:
                try:
                    f.close()
                except OSError:
                    pass
