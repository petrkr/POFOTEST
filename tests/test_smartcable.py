"""SmartCable framing against a fake device emulating the Portfolio ROM."""

import socket
import threading

from pofotest import smartcable as sc


class FakeDevice(threading.Thread):
    """Accepts one client; plays a Portfolio that sends `req` (AL=0) then
    receives a block (AL=1)."""

    def __init__(self, req):
        super().__init__(daemon=True)
        self.lsock = socket.socket()
        self.lsock.bind(("127.0.0.1", 0))
        self.lsock.listen(1)
        self.port = self.lsock.getsockname()[1]
        self.req, self.got = req, None

    def run(self):
        c, _ = self.lsock.accept()
        to_host = list(sc.frame(self.req))
        from_host = []
        phase = "send"
        f = c.makefile("rb")
        while True:
            m = f.read(2)
            if len(m) < 2:
                return
            op, v = m
            if op == sc.REQ_WATCH:
                c.sendall(bytes((sc.REP_WATCH, 1, 0, sc.EVT_PORT_C, 0, 1)))
            elif op == sc.REQ_CANCEL:
                c.sendall(bytes((sc.REP_CANCEL, 1, 0)))
            elif op == sc.REQ_SEND:
                c.sendall(bytes((sc.REP_SEND, 1, 0)))
                if phase == "send" and v == sc.SYNC:
                    pass
                elif phase == "send":           # ACK of our block
                    phase = "recv"
                else:
                    from_host.append(v)
            elif op == sc.REQ_RECEIVE:
                if phase == "send":
                    b = to_host.pop(0)
                elif not from_host:
                    b = sc.SYNC                  # Portfolio emits 'Z'
                else:
                    data = bytes(from_host[3:-1])
                    self.got = data
                    b = sc.checksum(data)
                c.sendall(bytes((sc.REP_RECEIVE, 1, b)))


def test_exchange():
    dev = FakeDevice(b"POFO\x00")
    dev.start()
    with sc.connect(port=dev.port) as s:
        s.watch_port_c()
        req, ok = s.exchange(b"\xde\xad\xbe\xef", timeout=3)
    assert req == b"POFO\x00" and ok
    assert dev.got == b"\xde\xad\xbe\xef"


def test_checksum():
    p = bytes(range(10))
    assert (len(p) + sum(p) + sc.checksum(p)) % 256 == 0
