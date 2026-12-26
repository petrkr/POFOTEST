"""pytest plugin. Enable it explicitly in the test directory's conftest.py::

    pytest_plugins = ["pofotest.pytest_plugin"]

ini keys (pytest.ini of the test directory, paths relative to it):

    pofotest_card       A: card: image built by make, or ``blank`` (unformatted),
                        ``empty`` (formatted, no files); unset = no card
    pofotest_card_id    card id file (default <card>.id; empty+missing = no check)
    pofotest_variants   e.g. "DEF= CC=C" (name=program suffix)
    pofotest_exp        expansion: smartcable | pofo_bridge | ...
    pofotest_run_base   run directories (default build/run)
    pofotest_timeout    wall-clock limit of the MAME session in s (default 240)
    pofotest_ready_timeout  wall s for the Lua server's first reply (default 15)
    pofotest_mame_args  extra MAME arguments

Environment:

    POFOTEST_MODE       headless (default) | window | attach
    POFOTEST_ATTACH     run dir of a running instance (mode attach)
    POFOTEST_HOLD=1     window mode: leave MAME open after the session
    POFOTEST_KEEP_RUN=1 keep NVRAM in the run dir
    POFOTEST_READY_TIMEOUT  overrides pofotest_ready_timeout
    MAME, MAME_ROMPATH  binary and ROM path

Fixtures: ``pofo_cfg``, ``mame`` (launched + booted :class:`pofotest.mame.mame.Mame`),
``run_dir``, ``artifacts``, ``variant``, ``runner`` (alias ``com``),
``run_com``, ``smartcable``, ``portbridge``.

Markers:

    pofo_exp(name)  skip unless the session runs with -exp <name>
    pofo_fresh      skip in attach mode (needs a freshly booted machine)
"""

import os
import shutil

import pytest

from pofotest import card, smartcable as _sc, portbridge as _pb
from pofotest.mame.artifacts import Artifacts
from pofotest.mame.mame import Mame
from pofotest.mame.process import supports_exp
from pofotest.mame.run import Runner


#: pofotest_card values passed to ``Mame(card_a=...)`` as they are
CARD_KEYWORDS = ("blank", "empty")


class Config:
    def __init__(self, config):
        root = str(config.rootpath)
        ini = config.getini

        def path(v):
            return os.path.join(root, v) if v else None

        self.mode = config.getoption("pofo_mode") or os.getenv("POFOTEST_MODE", "headless")
        if self.mode not in ("headless", "window", "attach"):
            raise pytest.UsageError(f"POFOTEST_MODE={self.mode!r}")
        self.attach_dir = config.getoption("pofo_attach") or os.getenv("POFOTEST_ATTACH")
        card_v = ini("pofotest_card")
        self.card = card_v if card_v in CARD_KEYWORDS else path(card_v)
        self.card_id = path(ini("pofotest_card_id")) or (
            self.card + ".id" if self.card and card_v not in CARD_KEYWORDS else None)
        self.variants = dict(v.split("=", 1) if "=" in v else (v, "")
                             for v in ini("pofotest_variants").split()) or {"DEF": ""}
        self.exp_wanted = ini("pofotest_exp") or None
        self.run_base = path(ini("pofotest_run_base") or "build/run")
        self.timeout = int(os.getenv("POFOTEST_TIMEOUT") or ini("pofotest_timeout") or 240)
        self.ready_timeout = float(os.getenv("POFOTEST_READY_TIMEOUT")
                                   or ini("pofotest_ready_timeout") or 15)
        self.mame_args = ini("pofotest_mame_args")
        self.mame = os.getenv("MAME", "mame")
        self.hold = os.getenv("POFOTEST_HOLD") == "1" and self.mode == "window"
        self.keep = os.getenv("POFOTEST_KEEP_RUN") == "1"
        self.exp = None
        self.exp_skip = None
        if self.exp_wanted:
            if self.mode == "attach":
                self.exp = self.exp_wanted         # whatever was started
            elif supports_exp(self.mame, self.exp_wanted):
                self.exp = self.exp_wanted
            else:
                self.exp_skip = f"{self.mame} has no -exp {self.exp_wanted} (set MAME=<patched build>)"


def pytest_addoption(parser):
    g = parser.getgroup("pofotest")
    g.addoption("--pofo-mode", dest="pofo_mode", default=None,
                choices=["headless", "window", "attach"])
    g.addoption("--pofo-attach", dest="pofo_attach", default=None, metavar="RUN_DIR")
    parser.addini("pofotest_card", "A: card image | blank | empty", default="")
    parser.addini("pofotest_card_id", "card id file", default="")
    parser.addini("pofotest_variants", "NAME=SUFFIX ...", default="DEF=")
    parser.addini("pofotest_exp", "MAME -exp option", default="")
    parser.addini("pofotest_run_base", "run directories", default="build/run")
    parser.addini("pofotest_timeout", "session wall-clock limit (s)", default="240")
    parser.addini("pofotest_ready_timeout", "Lua server first reply limit (s)", default="15")
    parser.addini("pofotest_mame_args", "extra MAME args", type="args", default=[])


def pytest_configure(config):
    config.addinivalue_line("markers", "pofo_exp(name): needs MAME -exp <name>")
    config.addinivalue_line("markers", "pofo_fresh: needs a freshly booted machine")
    config._pofotest = Config(config)


def pytest_runtest_setup(item):
    cfg = item.config._pofotest
    for m in item.iter_markers("pofo_exp"):
        if cfg.exp != m.args[0]:
            pytest.skip(cfg.exp_skip or f"session runs without -exp {m.args[0]}")
    if item.get_closest_marker("pofo_fresh") and cfg.mode == "attach":
        pytest.skip("attach mode: machine state is not fresh")


def pytest_generate_tests(metafunc):
    if "variant" in metafunc.fixturenames:
        names = list(metafunc.config._pofotest.variants)
        metafunc.parametrize("variant", names, ids=names)


@pytest.fixture(scope="session")
def pofo_cfg(request):
    return request.config._pofotest


@pytest.fixture(scope="session")
def mame(pofo_cfg):
    """The session's :class:`pofotest.mame.mame.Mame`, launched and booted to
    the DOS prompt (attach mode: attached to ``POFOTEST_ATTACH``)."""
    cfg = pofo_cfg
    if cfg.mode == "attach":
        if not cfg.attach_dir:
            pytest.exit("POFOTEST_MODE=attach needs POFOTEST_ATTACH=<run dir>", returncode=4)
        m = Mame().attach(cfg.attach_dir)
        try:
            yield m
        finally:
            m.close()
        return
    if cfg.card and cfg.card not in CARD_KEYWORDS and not os.path.isfile(cfg.card):
        pytest.exit(f"{cfg.card} missing - build it first (pytest never builds)", returncode=4)
    cid = card.read_id(cfg.card_id) if cfg.card_id and os.path.isfile(cfg.card_id) else None
    m = Mame(mame=cfg.mame, window=cfg.mode == "window", nvram="fresh",
             card_a=cfg.card, exp=cfg.exp, extra_args=cfg.mame_args,
             run_base=cfg.run_base, timeout=cfg.timeout, hold=cfg.hold,
             ready_timeout=cfg.ready_timeout).launch()
    try:
        m.boot(card_id=cid)
        yield m
    finally:
        m.close()
        if not cfg.keep:
            shutil.rmtree(os.path.join(m.run_dir, "nvram"), ignore_errors=True)


@pytest.fixture(scope="session")
def run_dir(mame):
    return mame.run_dir


@pytest.fixture
def artifacts(mame, run_dir, request):
    name = request.node.nodeid.rsplit("::", 1)[-1].replace("/", "_")
    return Artifacts(mame, os.path.join(run_dir, "artifacts", name))


@pytest.fixture
def runner(mame, artifacts, request, pofo_cfg):
    """:class:`pofotest.mame.run.Runner` for the test's ``variant`` (if the test
    uses it), at an empty DOS prompt."""
    variant = request.getfixturevalue("variant") if "variant" in request.fixturenames \
        else next(iter(pofo_cfg.variants))
    r = Runner(mame, variant, pofo_cfg.variants, artifacts)
    try:
        r.ensure_prompt()
    except RuntimeError as e:
        pytest.exit(f"MAME session wedged: {e}", returncode=2)
    return r


@pytest.fixture
def com(runner):
    """Alias of ``runner``."""
    return runner


@pytest.fixture
def run_com(runner):
    """``run_com("TTINY")`` -> rows between BEGIN and END."""
    return runner.run


@pytest.fixture(scope="session")
def _pofo_smartcable(mame, pofo_cfg):
    if pofo_cfg.exp != "smartcable":
        pytest.skip(pofo_cfg.exp_skip or "session runs without -exp smartcable")
    sc = _sc.connect()
    sc.watch_port_c()
    yield sc
    sc.close()


@pytest.fixture
def smartcable(_pofo_smartcable):
    """Session :class:`pofotest.smartcable.SmartCable`, reset around each test."""
    _pofo_smartcable.reset()
    yield _pofo_smartcable
    _pofo_smartcable.stop.set()
    _pofo_smartcable.reset()


@pytest.fixture(scope="session")
def _pofo_portbridge(mame, pofo_cfg):
    if pofo_cfg.exp != "pofo_bridge":
        pytest.skip(pofo_cfg.exp_skip or "session runs without -exp pofo_bridge")
    pb = _pb.connect()
    yield pb
    pb.close()


@pytest.fixture
def portbridge(_pofo_portbridge):
    """Session :class:`pofotest.portbridge.PortBridge`; event log cleared
    before each test."""
    _pofo_portbridge.events(clear=True)
    return _pofo_portbridge
