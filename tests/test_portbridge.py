import socket
import threading

from pofotest import portbridge as pb


def test_portbridge_roundtrip():
    ls = socket.socket()
    ls.bind(("127.0.0.1", 0))
    ls.listen(1)
    got = []

    def dev():
        c, _ = ls.accept()
        c.sendall(bytes((pb.REG_C, 0x01, pb.REG_A, 0x5A)))
        got.append(c.recv(2))
        c.sendall(bytes((pb.REG_C, 0x03)))
        c.recv(1)

    t = threading.Thread(target=dev, daemon=True)
    t.start()
    with pb.connect(port=ls.getsockname()[1]) as b:
        assert b.wait_a(lambda v: v == 0x5A, 2) == 0x5A
        assert b.c == 0x01
        b.set_c(0x02)
        assert b.wait_c(lambda v: v & 2, 2) == 0x03
        assert [e[1:] for e in b.events()] == [("C", 1), ("A", 0x5A), ("C", 3)]
    assert got == [bytes((pb.REG_C, 0x02))]
