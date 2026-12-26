"""Ctl against a Python stand-in for server.lua (same file protocol)."""

import os
import re
import threading
import time

import pytest

from pofotest.mame.ctl import Ctl, LuaError


class FakeServer(threading.Thread):
    def __init__(self, d):
        super().__init__(daemon=True)
        self.d, self.seq, self.stop = d, 1, False
        self.out = open(os.path.join(d, "out"), "a", buffering=1)

    def run(self):
        while not self.stop:
            p = os.path.join(self.d, f"cmd_{self.seq}.lua")
            if not os.path.exists(p):
                time.sleep(0.002)
                continue
            code = open(p).read()
            os.remove(p)
            self.seq += 1
            open(os.path.join(self.d, "next"), "w").write(str(self.seq))
            for v in re.findall(r"print\(tostring\((\d+)\)\)", code):
                self.out.write(v + "\n")
            if "boom" in code:
                self.out.write("MAMECTL_ERROR: boom\n")
            self.out.write(re.search(r'print\("(MAMECTL_DONE:\w+)"\)', code)[1] + "\n")


def test_run_eval_error_and_reattach(tmp_path):
    d = str(tmp_path)
    srv = FakeServer(d)
    srv.start()
    c = Ctl(d, timeout=2)
    assert c.eval("42") == "42"
    with pytest.raises(LuaError, match="boom"):
        c.run("boom()")
    with pytest.raises(RuntimeError, match="another client"):
        Ctl(d)
    c.close()
    c2 = Ctl(d, timeout=2)                  # continues the sequence
    assert c2.eval("7") == "7"
    c2.close()
    srv.stop = True


def test_dead_mame_fails_fast(tmp_path):
    from pofotest.mame.ctl import MameGone
    c = Ctl(str(tmp_path), timeout=5, alive=lambda: False)
    t = time.monotonic()
    with pytest.raises(MameGone):
        c.run("x()")
    assert time.monotonic() - t < 1
