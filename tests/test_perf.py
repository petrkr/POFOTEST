"""m.perf.measure against a real MAME (headless; skipped without MAME/ROMs)."""

import pytest

from pofotest.mame.mame import Mame
from test_mame import ROMPATH, _have_pofo

pytestmark = pytest.mark.skipif(not _have_pofo(), reason="MAME with pofo ROMs not found")

LCD = ("io", 0x8010, 0x8011)


@pytest.fixture(scope="module")
def m(tmp_path_factory):
    with Mame(rompath=ROMPATH, run_base=str(tmp_path_factory.mktemp("run")),
              timeout=240) as m:
        m.throttle(False)
        m.boot()
        yield m


def test_key_latency_idle(m):
    with m.perf.measure(watch=[LCD, ("program", 0x0, 0x0)], profile=True,
                        timeline=True) as r:
        m.keys.press("enter")
    assert r.end == "idle"
    assert [v for _, v in r.keys] == [1, 0]
    first, last, n = r.writes[0]
    assert n > 0 and r.first_key < first <= last < r.idle
    assert r.writes[1] == (None, None, 0)
    assert 0 < r.idle - r.first_key < 1.0
    assert r.samples and sum(r.samples.values()) == len(r.timeline)
    ts = [t for t, _, _ in r.timeline]
    assert ts == sorted(ts)


def test_no_action(m):
    with m.perf.measure(watch=[LCD]) as r:
        pass
    assert r.end == "idle" and r.keys == [] and r.first_key is None
    assert r.samples == {} and r.timeline == []


def test_quiet(m):
    with m.perf.measure(watch=[LCD], quiet=0.001) as r:
        m.keys.press("esc")
    assert r.end == "quiet"                 # wins over idle when both hold
    assert r.idle is not None               # still reported
    with m.perf.measure(watch=[LCD], quiet=0.001) as r:
        pass
    assert r.end == "idle"                  # no write at all: quiet never applies
    m.keys.press("enter")


def test_abort_then_measure_again(m):
    with pytest.raises(KeyError):
        with m.perf.measure(watch=[LCD]):
            raise KeyError("x")
    with m.perf.measure(watch=[LCD]) as r:
        m.keys.press("enter")
    assert r.end == "idle" and r.writes[0][2] > 0


def test_wait_idle_result(m):
    assert m.wait_idle() is True            # DOS prompt: waits for a key
    assert m.wait_idle(0.0) is False        # no time to see 40 ms of halt
