"""``python -m pofotest`` / ``pofotest``.

start    launch MAME (window by default), optionally boot; prints the run
         dir and keeps MAME up until it is closed (Ctrl-C exits it)
screen   print the screen of a running instance
press    tap keys            (pofotest press RUN_DIR down down enter)
type     type a line         (pofotest type RUN_DIR "dir a:")
lua      run a Lua chunk     (pofotest lua RUN_DIR 'print(h.vram(40))')
card     build a test card   (pofotest card IMAGE FILE...)
"""

import argparse
import signal
import sys

from pofotest import card
from pofotest.mame.mame import Mame


def _card_arg(v):
    return None if v in (None, "none") else v


def cmd_start(a):
    m = Mame(window=not a.headless, nvram=a.nvram,
             card_a=a.files if a.files else _card_arg(a.card), exp=a.exp,
             run_dir=a.run_dir, run_base=a.run_base, hold=True,
             throttle=False if a.nothrottle else None).launch()
    print(m.run_dir, flush=True)
    try:
        if a.boot:
            print("prompt:", m.boot(), flush=True)
        m.ctl.close()                   # let other clients attach
        m.wait()
    except KeyboardInterrupt:
        m.proc.terminate()
        m.proc.wait()
    finally:
        m.hold = False
        try:
            m.close()
        except Exception:
            pass
    return 0


def cmd_screen(a):
    with Mame().attach(a.run_dir) as m:
        print(m.screen)
    return 0


def cmd_press(a):
    with Mame().attach(a.run_dir) as m:
        m.keys.press(*a.keys)
    return 0


def cmd_type(a):
    with Mame().attach(a.run_dir) as m:
        m.keys.type_line(a.text)
    return 0


def cmd_lua(a):
    with Mame().attach(a.run_dir) as m:
        for line in m.lua(a.code):
            print(line)
    return 0


def cmd_card(a):
    cid = card.build_test_card(a.image, a.files, size_kb=a.size)
    print(cid)
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="pofotest", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("start")
    s.add_argument("--headless", action="store_true")
    s.add_argument("--nothrottle", action="store_true")
    s.add_argument("--nvram", default="fresh", help="fresh | keep | PATH")
    s.add_argument("--card", default=None,
                   help="none | blank | empty | keep | IMAGE (or give FILES)")
    s.add_argument("--exp", default=None, help="smartcable | pofo_bridge | ...")
    s.add_argument("--run-dir", default=None)
    s.add_argument("--run-base", default=None)
    s.add_argument("--boot", action="store_true", help="boot to the DOS prompt")
    s.add_argument("files", nargs="*", help="files for a formatted A: card")
    s.set_defaults(fn=cmd_start)

    for name, fn in (("screen", cmd_screen),):
        q = sub.add_parser(name)
        q.add_argument("run_dir")
        q.set_defaults(fn=fn)
    q = sub.add_parser("press")
    q.add_argument("run_dir")
    q.add_argument("keys", nargs="+")
    q.set_defaults(fn=cmd_press)
    q = sub.add_parser("type")
    q.add_argument("run_dir")
    q.add_argument("text")
    q.set_defaults(fn=cmd_type)
    q = sub.add_parser("lua")
    q.add_argument("run_dir")
    q.add_argument("code")
    q.set_defaults(fn=cmd_lua)
    q = sub.add_parser("card")
    q.add_argument("image")
    q.add_argument("files", nargs="*")
    q.add_argument("--size", type=int, default=card.SIZE_KB, help="KiB")
    q.set_defaults(fn=cmd_card)

    a = p.parse_args(argv)
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
