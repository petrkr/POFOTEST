"""Client for MAME's ``-exp smartcable`` device (TCP 127.0.0.1:9997).

The device does the Smart Cable bit-level handshake itself; this side
works in bytes. Wire format (2-byte requests, 3-byte replies)::

    {1, b}  send b to the Portfolio      -> {0x81, ok, 0}
    {2, 0}  receive a byte               -> {0x82, ok, byte}
    {3, 1}  watch Port C                 -> {0x83, 1, val} + async {0x84, 0, portC}
    {4, 0}  cancel pending request       -> {0x85, 1, 0}

ROM block framing (both directions)::

    0xA5, len lo, len hi, payload, chk    sum(len + payload + chk) == 0 mod 256

- Portfolio sends (ROM AL=0): it signals on Port C; the host sends 'Z',
  receives the block and returns ``chk`` as ACK  -> :meth:`recv_block`.
- Portfolio receives (ROM AL=1): it emits 'Z'; the host sends the block
  and receives ``chk`` as ACK                    -> :meth:`send_block`.
"""

import socket
import threading
import time

PORT = 9997
REQ_SEND, REQ_RECEIVE, REQ_WATCH, REQ_CANCEL = 1, 2, 3, 4
REP_SEND, REP_RECEIVE, REP_WATCH, EVT_PORT_C, REP_CANCEL = 0x81, 0x82, 0x83, 0x84, 0x85
SYNC, START = ord("Z"), 0xA5
BYTE_TIMEOUT = 0.5


def checksum(payload: bytes) -> int:
    n = len(payload)
    return (-(n & 0xFF) - (n >> 8) - sum(payload)) & 0xFF


def frame(payload: bytes) -> bytes:
    n = len(payload)
    return bytes((START, n & 0xFF, n >> 8)) + bytes(payload) + bytes((checksum(payload),))


class SmartCable:
    """One connection to the device (it serves a single client)."""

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
        self._buf = b""
        self.port_c_events = []
        #: set from another thread to abort a pending send/recv_block
        self.stop = threading.Event()

    # -- device level --------------------------------------------------------

    def _msg(self, timeout):
        deadline = time.monotonic() + timeout
        while len(self._buf) < 3:
            left = deadline - time.monotonic()
            if left <= 0:
                return None
            self.sock.settimeout(left)
            try:
                chunk = self.sock.recv(4096)
            except socket.timeout:
                return None
            if not chunk:
                raise ConnectionError("smartcable device closed the connection")
            self._buf += chunk
        m, self._buf = self._buf[:3], self._buf[3:]
        return m

    def _reply(self, rep, timeout):
        deadline = time.monotonic() + timeout
        while True:
            m = self._msg(max(deadline - time.monotonic(), 0))
            if m is None:
                return None
            if m[0] == EVT_PORT_C:
                self.port_c_events.append(m[2])
            elif m[0] == rep:
                return m

    def cancel(self):
        self.sock.sendall(bytes((REQ_CANCEL, 0)))
        self._reply(REP_CANCEL, BYTE_TIMEOUT)

    def reset(self):
        """Cancel any pending request, drop buffered replies/events."""
        self.cancel()
        while self._msg(0.1) is not None:
            pass
        self._buf = b""
        self.port_c_events = []
        self.stop.clear()

    def close(self):
        try:
            self.reset()
        except OSError:
            pass
        finally:
            self.sock.close()

    def send_byte(self, v) -> bool:
        """Clock one byte to the Portfolio; False if it did not take it."""
        self.sock.sendall(bytes((REQ_SEND, v & 0xFF)))
        m = self._reply(REP_SEND, BYTE_TIMEOUT)
        if m is None:
            self.cancel()
            return False
        return m[1] == 1

    def recv_byte(self, timeout=BYTE_TIMEOUT):
        """One byte from the Portfolio, or None."""
        self.sock.sendall(bytes((REQ_RECEIVE, 0)))
        m = self._reply(REP_RECEIVE, timeout)
        if m is None:
            self.cancel()
            return None
        return m[2] if m[1] == 1 else None

    def watch_port_c(self):
        """Enable async Port C change events."""
        self.sock.sendall(bytes((REQ_WATCH, 1)))
        if not self._reply(REP_WATCH, 2.0):
            raise TimeoutError("no Port C watch reply")

    def wait_port_c(self, timeout):
        """Port C value of the next change event, or None."""
        if self.port_c_events:
            return self.port_c_events.pop(0)
        deadline = time.monotonic() + timeout
        while not self.stop.is_set():
            m = self._msg(min(max(deadline - time.monotonic(), 0), 0.2))
            if m is not None and m[0] == EVT_PORT_C:
                return m[2]
            if time.monotonic() >= deadline:
                return None
        return None

    # -- ROM block framing -----------------------------------------------------

    def recv_block(self, timeout=15.0, wait_port_c=True, max_len=0xFFFF):
        """Portfolio -> host block; payload or None.

        :param wait_port_c: wait for the Portfolio's Port C signal before
            syncing (needs :meth:`watch_port_c`); False = keep offering 'Z'.
        """
        deadline = time.monotonic() + timeout
        if wait_port_c and self.wait_port_c(timeout) is None:
            return None
        while time.monotonic() < deadline and not self.stop.is_set():
            if not self.send_byte(SYNC):
                continue
            if self.recv_byte() != START:
                continue
            lo, hi = self.recv_byte(), self.recv_byte()
            if lo is None or hi is None:
                continue
            n = lo | (hi << 8)
            if n > max_len:
                continue
            data = bytearray()
            for _ in range(n):
                b = self.recv_byte()
                if b is None:
                    break
                data.append(b)
            else:
                cs = self.recv_byte()
                if cs == checksum(bytes(data)):
                    self.send_byte(cs)          # ACK
                    return bytes(data)
        return None

    def send_block(self, payload: bytes, timeout=15.0) -> bool:
        """Host -> Portfolio block (after its 'Z'); True if ACKed."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and not self.stop.is_set():
            # keep a receive pending: the ROM's sync attempt is short (~2 s)
            if self.recv_byte(3.0) != SYNC:
                continue
            if all(self.send_byte(b) for b in frame(payload)):
                return self.recv_byte() == checksum(payload)
        return False

    def exchange(self, payload: bytes, timeout=15.0):
        """Receive the Portfolio's request block, then send ``payload``
        as the reply; returns ``(request, acked)``."""
        req = self.recv_block(timeout)
        return req, (self.send_block(payload, timeout) if req is not None else False)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def connect(host="127.0.0.1", port=PORT, connect_timeout=10.0) -> SmartCable:
    return SmartCable(host, port, connect_timeout)


def in_thread(fn, *args):
    """Run ``fn(*args)`` in a daemon thread; returns ``join(timeout)`` that
    gives fn's result or re-raises its exception."""
    res = {}

    def target():
        try:
            res["v"] = fn(*args)
        except BaseException as e:
            res["e"] = e

    t = threading.Thread(target=target, daemon=True)
    t.start()

    def join(timeout=None):
        t.join(timeout)
        if t.is_alive():
            raise TimeoutError(f"{fn!r} still running")
        if "e" in res:
            raise res["e"]
        return res.get("v")
    return join
