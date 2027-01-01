"""MAME process level: command line, hermetic dirs, NVRAM/card preparation,
instance lock, attach info.

Layout of a run directory::

    <run_dir>/
      cmd/            command channel (cmd_<n>.lua, next, out)
      nvram/pofo/     NVRAM; ccma_ram = A: card image
      cfg/ ini/ snap/ ...   hermetic MAME dirs (~/.mame is never read)
      console.log     MAME stdout/stderr
      ctl.log         sent chunks and reply lines
      pofotest.json   launch parameters (read by attach)

Only one MAME launched by pofotest runs at a time (host-wide flock).
"""

import fcntl
import json
import os
import shutil
import subprocess
import threading
import time
import xml.etree.ElementTree as ET
from collections import namedtuple

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER_LUA = os.path.join(HERE, "lua", "server.lua")
CARD_FILE = ("nvram", "pofo", "ccma_ram")

#: result of :func:`start`
Started = namedtuple("Started", "run_dir cmd_dir proc lock killer")


#: ``-exp`` devices that listen on a fixed TCP port: one MAME per port
TCP_EXP = {"smartcable": 9997, "pofo_bridge": 9999}


def _lock_path(port):
    base = os.getenv("XDG_RUNTIME_DIR") or "/tmp"
    return os.path.join(base, f"pofotest-tcp{port}.lock")


def acquire_exp_lock(exp):
    """Host-wide lock of the TCP port of ``exp`` (see :data:`TCP_EXP`);
    None for other devices, any number of those instances may run. Waits
    ``$POFOTEST_LOCK_WAIT`` seconds (default 600) for a busy port.
    Returns the open lock file or None."""
    port = TCP_EXP.get(exp)
    if port is None:
        return None
    path = _lock_path(port)
    f = open(path, "w")
    deadline = time.monotonic() + float(os.getenv("POFOTEST_LOCK_WAIT", "600"))
    while True:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if time.monotonic() >= deadline:
                f.close()
                raise RuntimeError(f"TCP port {port} of -exp {exp} is busy: "
                                   f"another pofotest MAME runs ({path})") from None
            time.sleep(0.5)
    f.write(str(os.getpid()))
    f.flush()
    return f


_listxml_cache = {}


def machine_info(mame, system="pofo"):
    """``(features, exp_options)`` from ``-listxml``: imperfect/unemulated
    (type, status) pairs and the names of the ``exp`` slot options."""
    key = (mame, system)
    if key not in _listxml_cache:
        feats, exps = [], set()
        try:
            out = subprocess.run([mame, "-listxml", system], capture_output=True,
                                 text=True, timeout=60, check=True).stdout
            root = ET.fromstring(out).find(f"machine[@name='{system}']")
            feats = [(f.get("type"), f.get("status")) for f in root.findall("feature")
                     if f.get("status") in ("imperfect", "unemulated")]
            for slot in root.findall("slot"):
                if slot.get("name") == "exp":
                    exps = {o.get("name") for o in slot.findall("slotoption")}
        except Exception:
            # -listxml failed: guess stock MAME's pofo (graphics imperfect).
            # An empty list is valid (patched builds) and must stay empty,
            # else pofo.cfg mismatches and the warning screen is shown.
            feats = [("graphics", "imperfect")]
        _listxml_cache[key] = (feats, exps)
    return _listxml_cache[key]


def supports_exp(mame, exp) -> bool:
    """True if this MAME binary offers ``-exp <exp>`` for pofo."""
    return exp in machine_info(mame)[1]


def _hermetic_dirs(mame, run_dir):
    d = {k: os.path.join(run_dir, k) for k in
         ("cfg", "snap", "diff", "state", "inp", "comments", "ini")}
    for p in d.values():
        os.makedirs(p, exist_ok=True)
    # skip_warnings is a ui.ini option, not accepted on the command line
    with open(os.path.join(d["ini"], "ui.ini"), "w") as f:
        f.write("skip_warnings 1\n")
    # the warning screen is skipped only if acknowledged before (pofo.cfg),
    # listing the machine's imperfect/unemulated features
    now = int(time.time())
    feats = "".join(f'            <feature device="pofo" type="{t}" status="{s}" />\n'
                    for t, s in machine_info(mame)[0])
    with open(os.path.join(d["cfg"], "pofo.cfg"), "w") as f:
        f.write('<?xml version="1.0"?>\n<mameconfig version="10">\n'
                '    <system name="pofo">\n'
                f'        <ui_warnings launched="{now}" warned="{now}">\n{feats}'
                '        </ui_warnings>\n    </system>\n</mameconfig>\n')
    return d


def build_cmd(mame, run_dir, *, rompath=None, window=False,
              card=True, exp=None, extra=()):
    """MAME command line for a run directory (creates the hermetic dirs)."""
    d = _hermetic_dirs(mame, run_dir)
    cmd = [mame, "pofo", "-inipath", d["ini"],
           "-nvram_directory", os.path.join(run_dir, "nvram"),
           "-cfg_directory", d["cfg"], "-snapshot_directory", d["snap"],
           "-diff_directory", d["diff"], "-state_directory", d["state"],
           "-input_directory", d["inp"], "-comment_directory", d["comments"],
           "-autoboot_script", SERVER_LUA, "-autoboot_delay", "0",
           "-skip_gameinfo", "-sound", "none"]
    if card:
        cmd += ["-ccma", "ram"]
    if exp:
        cmd += ["-exp", exp]
    cmd += ["-window"] if window else ["-video", "none"]
    if rompath:
        cmd += ["-rompath", rompath]
    return cmd + list(extra)


def new_run_dir(base):
    os.makedirs(base, exist_ok=True)
    stem = os.path.join(base, time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}")
    d, n = stem, 1
    while True:
        try:
            os.makedirs(d)
            return d
        except FileExistsError:
            n += 1
            d = f"{stem}-{n}"


def prepare_nvram(run_dir, nvram, card_a):
    """nvram: "fresh" | "keep" | <run dir or nvram dir to copy>.
    card_a: None (no card) | "keep" | "blank" | "empty" | <image path> |
    list of files (built into a FAT12 image). Returns True if a card is used."""
    nv = os.path.join(run_dir, "nvram")
    card_path = os.path.join(run_dir, *CARD_FILE)
    if nvram == "fresh":
        shutil.rmtree(nv, ignore_errors=True)
    elif nvram == "keep":
        pass
    else:
        src = os.path.join(nvram, "nvram") if os.path.isdir(os.path.join(nvram, "nvram")) else nvram
        if not os.path.isdir(src):
            raise FileNotFoundError(f"nvram source {nvram!r} not found")
        shutil.rmtree(nv, ignore_errors=True)
        shutil.copytree(src, nv)
    os.makedirs(os.path.dirname(card_path), exist_ok=True)

    if card_a is None:
        if os.path.exists(card_path):
            os.remove(card_path)
        return False
    if card_a == "keep":
        return True
    from pofotest import card
    if card_a == "blank":
        if os.path.exists(card_path):
            os.remove(card_path)          # MAME starts with an unformatted card
    elif card_a == "empty":
        card.build(card_path, [])
    elif isinstance(card_a, (list, tuple)):
        card.build(card_path, card_a)
    else:
        shutil.copy(card_a, card_path)
    return True


def start(*, mame, rompath, window, nvram, card_a, exp, extra_args,
          run_dir, run_base, timeout) -> Started:
    """Take the TCP port lock (:func:`acquire_exp_lock`), prepare the run
    dir and spawn MAME.

    ``timeout`` (wall seconds or None) arms a kill timer (+30 s grace).
    """
    if exp and not supports_exp(mame, exp):
        raise RuntimeError(f"{mame} has no -exp {exp} for pofo")
    lock = acquire_exp_lock(exp)
    try:
        if run_dir is None:
            if nvram == "keep":
                raise ValueError('nvram="keep" needs run_dir')
            run_dir = new_run_dir(run_base or os.path.join(os.getcwd(), "build", "run"))
        run_dir = os.path.abspath(run_dir)
        os.makedirs(run_dir, exist_ok=True)
        has_card = prepare_nvram(run_dir, nvram, card_a)
        cmd_dir = os.path.join(run_dir, "cmd")
        shutil.rmtree(cmd_dir, ignore_errors=True)
        os.makedirs(cmd_dir)
        cmd = build_cmd(mame, run_dir, rompath=rompath, window=window,
                        card=bool(has_card), exp=exp, extra=extra_args)
        info = os.path.join(run_dir, "pofotest.json")
        with open(info, "w") as f:
            json.dump({"cmd": cmd, "pid": None, "exp": exp, "window": window}, f, indent=1)
        log = open(os.path.join(run_dir, "console.log"), "w")
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=log,
                                stderr=subprocess.STDOUT, cwd=run_dir,
                                env=dict(os.environ, MAMECTL_DIR=cmd_dir))
        log.close()
        with open(info, "w") as f:
            json.dump({"cmd": cmd, "pid": proc.pid, "exp": exp, "window": window}, f, indent=1)
        killer = None
        if timeout:
            killer = threading.Timer(timeout + 30, proc.kill)
            killer.daemon = True
            killer.start()
        return Started(run_dir, cmd_dir, proc, lock, killer)
    except BaseException:
        if lock:
            lock.close()
        raise


def attach_info(run_dir):
    """``(run_dir, cmd_dir, alive)`` for a running pofotest instance;
    ``alive()`` checks the pid from ``pofotest.json``."""
    run_dir = os.path.abspath(run_dir)
    cmd_dir = os.path.join(run_dir, "cmd")
    if not os.path.isdir(cmd_dir):
        raise FileNotFoundError(f"{cmd_dir}: not a pofotest run directory")
    pid = None
    try:
        with open(os.path.join(run_dir, "pofotest.json")) as f:
            pid = json.load(f).get("pid")
    except (OSError, ValueError):
        pass

    def alive():
        if not pid:
            return True
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False

    if not alive():
        raise RuntimeError(f"MAME (pid {pid}) of {run_dir} is not running")
    return run_dir, cmd_dir, alive
