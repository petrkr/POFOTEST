"""Client for MAME's ``-exp pofo_bridge`` device (TCP 127.0.0.1:9999).

Raw access to the expansion i8255 ports - no protocol on top. Messages in
both directions are ``{reg, value}`` byte pairs, ``reg`` 0 = port A,
1 = port C, 2 = port B.

- MAME -> host: pushed whenever the Portfolio writes the port's output
  (best effort: dropped if the host does not keep up).
- host -> MAME: the value the Portfolio reads on that port's input.

Port B: reserved id 2; the MAME device does not wire it yet (it logs and
drops it).
"""

import socket
import threading
import time

PORT = 9999
REG_A, REG_C, REG_B = 0, 1, 2


class PortBridge:
    """One connection to the device (it serves a single client).

    :attr a, b, c: last value the Portfolio wrote (None = none yet).
    """

    def __init__(self, host="127.0.0.1", port=PORT, connect_timeout=10.0):
        deadline = time.monotonic() + connect_timeout
        while True:
            try:
                self.sock = socket.create_connection((host, port), timeout=1.0)
                break
            except OSError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.1)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.sock.settimeout(None)
        self.a = self.b = self.c = None
        self._events = []           # (monotonic time, reg, value)
        self._cond = threading.Condition()
        self._closed = False
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()

    def _read_loop(self):
        buf = b""
        try:
            while True:
                chunk = self.sock.recv(4096)
                if not chunk:
                    break
                buf += chunk
                now = time.monotonic()
                with self._cond:
                    while len(buf) >= 2:
                        reg, val = buf[0], buf[1]
                        buf = buf[2:]
                        if reg == REG_A:
                            self.a = val
                        elif reg == REG_B:
                            self.b = val
                        elif reg == REG_C:
                            self.c = val
                        self._events.append((now, reg, val))
                    self._cond.notify_all()
        except OSError:
            pass
        with self._cond:
            self._closed = True
            self._cond.notify_all()

    def _set(self, reg, value):
        self.sock.sendall(bytes((reg, value & 0xFF)))

    def set_a(self, value):
        """Value the Portfolio reads on port A."""
        self._set(REG_A, value)

    def set_b(self, value):
        """Value the Portfolio reads on port B (not wired in MAME yet)."""
        self._set(REG_B, value)

    def set_c(self, value):
        """Value the Portfolio reads on port C."""
        self._set(REG_C, value)

    def _wait(self, reg, pred, timeout):
        """Level wait: return as soon as the port's latest value (already
        received or a later push) satisfies ``pred``."""
        deadline = time.monotonic() + timeout
        with self._cond:
            cur = {REG_A: self.a, REG_B: self.b, REG_C: self.c}[reg]
            if cur is not None and pred(cur):
                return cur
            start = len(self._events)
            while True:
                for _, r, v in self._events[start:]:
                    if r == reg and pred(v):
                        return v
                start = len(self._events)
                left = deadline - time.monotonic()
                if left <= 0:
                    raise TimeoutError(f"port {'ACB'[reg]}: no matching value in {timeout}s")
                if self._closed:
                    raise ConnectionError("pofo_bridge closed the connection")
                self._cond.wait(left)

    def wait_a(self, pred=lambda v: True, timeout=5.0):
        return self._wait(REG_A, pred, timeout)

    def wait_b(self, pred=lambda v: True, timeout=5.0):
        return self._wait(REG_B, pred, timeout)

    def wait_c(self, pred=lambda v: True, timeout=5.0):
        return self._wait(REG_C, pred, timeout)

    def events(self, clear=False):
        """All pushes so far as ``(time, port, value)``, port "A"/"B"/"C"."""
        with self._cond:
            ev = [(t, "ACB"[r] if r < 3 else r, v) for t, r, v in self._events]
            if clear:
                self._events.clear()
        return ev

    def close(self):
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        self.sock.close()
        self._reader.join(2)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def connect(host="127.0.0.1", port=PORT, connect_timeout=10.0) -> PortBridge:
    return PortBridge(host, port, connect_timeout)
