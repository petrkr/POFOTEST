"""m.screen.expect against a real MAME (headless; skipped without MAME/ROMs)."""

import pytest

from pofotest.mame.mame import Mame
from pofotest.mame.screen import ScreenTimeout
from test_mame import ROMPATH, _have_pofo

pytestmark = pytest.mark.skipif(not _have_pofo(), reason="MAME with pofo ROMs not found")


@pytest.fixture(scope="module")
def m(tmp_path_factory):
    with Mame(rompath=ROMPATH, run_base=str(tmp_path_factory.mktemp("run")),
              timeout=240) as m:
        m.throttle(False)
        m.boot()
        yield m


def _flash(m, text, row=7, ms=5):
    """Show `text` in text VRAM row `row` for `ms` emulated ms, then restore."""
    addr = row * 40
    m.lua(f"""
local sp = manager.machine.devices[":hd61830"].spaces["videoram"]
local old = {{}}
for i = 0, {len(text) - 1} do old[i] = sp:read_u8({addr} + i) end
local s = "{text}"
for i = 1, #s do sp:write_u8({addr} + i - 1, s:byte(i)) end
emu.wait({ms / 1000})
for i = 0, {len(text) - 1} do sp:write_u8({addr} + i, old[i]) end""")


def test_catches_short_lived_text(m):
    with m.screen.expect("FLASH!", timeout=0.0) as s:
        _flash(m, "FLASH!")
    assert s.needle == "FLASH!" and s.t > 0
    assert not m.screen.read().has("FLASH!")


def test_first_of_several_needles(m):
    with m.screen.expect("nope", "Operating System", timeout=2.0) as s:
        m.keys.type_line("ver")
    assert s.needle == "Operating System"


def test_appears_after_the_block(m):
    with m.screen.expect("LATE!", timeout=1.0) as s:     # written 0.2 s later
        m.lua("""
local sp = manager.machine.devices[":hd61830"].spaces["videoram"]
local co = coroutine.create(function()
  emu.wait(0.2)
  local s = "LATE!"
  for i = 1, #s do sp:write_u8(280 + i - 1, s:byte(i)) end
end)
coroutine.resume(co)""")
    assert s.needle == "LATE!" and s.t >= 0.2
    m.keys.press("esc", "enter")


def test_timeout_and_abort(m):
    with pytest.raises(ScreenTimeout, match="none of"):
        with m.screen.expect("never there", timeout=0.1):
            pass
    with pytest.raises(KeyError):
        with m.screen.expect("never there"):
            raise KeyError("x")
    with m.screen.expect("FLASH!", timeout=0.0) as s:     # works again
        _flash(m, "FLASH!")
    assert s.needle == "FLASH!"
