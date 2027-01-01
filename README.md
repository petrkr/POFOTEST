# POFOTEST - Atari Portfolio testing framework

Low-level tools for testing Atari Portfolio software in MAME (`pofo`).
A plain Python library first; the pytest plugin is a thin layer on top.
Standalone: knows nothing about any project protocol or build variants.

## Layout

```
pofotest/
  mame/mame.py      Mame: launch/attach/close, boot, reset, throttle, lua/eval/settle
  mame/process.py   command line, hermetic dirs, NVRAM/card prep, TCP port lock
  mame/ctl.py       Lua command channel (cmd_<n>.lua -> out), internal
  mame/lua/         server.lua (-autoboot_script), helpers.lua (keys, perf, memory, VRAM, ...)
  mame/screen.py    Screen (m.screen), Rows (40x8 text + raw VRAM, box_extent)
  mame/graphics.py  Bitmap: 240x64 graphics LCD, decode, ASCII art, compare, PNG
  mame/keys.py      Keys (m.keys), paced by the ROM
  mame/memory.py    Memory (m.memory)
  mame/perf.py      Perf (m.perf): emulated-time measurements around any action
  mame/rom.py       Rom (m.rom): built-in ROM UI actions
  mame/run.py       Runner: run a program via RUN.BAT (BEGIN/END)
  mame/artifacts.py Artifacts: per-test screenshots/text/VRAM
  card.py           FAT12 card images (mtools), test card (AUTOEXEC id + RUN.BAT)
  smartcable.py     client for -exp smartcable (TCP 9997)
  portbridge.py     client for -exp pofo_bridge (TCP 9999)
  cli.py            python -m pofotest
  pytest_plugin.py  fixtures + markers
pofotest.mk         make include: pofotest_card, pofotest-venv
tests/              self-tests (offline + MAME smoke tests)
```

Imports are always from the defining module (no re-exports):

```python
from pofotest.mame.mame import Mame
from pofotest.mame.run import Runner
from pofotest.mame.artifacts import Artifacts
from pofotest.mame.ctl import Ctl, LuaError, MameGone
from pofotest.mame.screen import Rows, Seen, ScreenTimeout, GraphicsTimeout, SINGLE, DOUBLE
from pofotest.mame.graphics import Bitmap, decode, from_ascii, compare
from pofotest.mame.perf import Measurement
from pofotest.mame.process import supports_exp
from pofotest import card, smartcable, portbridge
```

## Principles

- MAME always runs at real speed (headless and window). Speed-ups are
  explicit and at run time only: `m.throttle(False)`.
- Every wait polls the screen in emulated time (`emu.wait` inside MAME):
  no fixed delays, no `-seconds_to_run`.
- Keys are paced by the machine, not by delays: each key change waits
  until the ROM read it (see Keyboard below).
- Hermetic: each run has its own `ini/`, `cfg/`, `nvram/`, ... in the run
  directory; `~/.mame/*.ini` is never read (ROM path defaults to
  `$MAME_ROMPATH`, else `~/.mame/roms`). The MAME warning screen is skipped
  via `skip_warnings 1` + `<ui_warnings>` in `cfg/pofo.cfg`, whose feature
  list is taken from `-listxml` of the binary used.
- Any number of pofotest MAMEs in parallel, except `-exp smartcable` /
  `pofo_bridge` (fixed TCP port 9997 / 9999): one per port, a second one
  waits up to `$POFOTEST_LOCK_WAIT` s (default 600) for
  `$XDG_RUNTIME_DIR/pofotest-tcp<port>.lock`. One client per instance.

## Library

```python
from pofotest import smartcable
from pofotest.mame.mame import Mame
from pofotest.mame.run import Runner

with Mame(window=True, card_a="build/ccma_ram", exp="smartcable") as m:
    m.boot(card_id="1a2b3c4d")
    rows = Runner(m).run("TTINY")
    m.keys.combo("atari", "s")
    m.screen                       # REPL shows the 40x8 screen
    sc = smartcable.connect()
```

`Mame(...)` only stores configuration. `launch(**overrides)` starts MAME
(overrides last for that launch, e.g. `m.launch(nvram="keep")`),
`attach(run_dir)` connects to a running instance, `close()` exits (owned) or
detaches (attached); `launch()` may be called again afterwards. `with
Mame(...)` launches if not running and closes on exit.

For interactive use without `with`: `m = Mame(window=True, timeout=None).launch()`
(the default `timeout` of 240 s would exit MAME).

| member | |
|---|---|
| `m.boot(language, date, time, card_id, timeout, trace)` | boot to the DOS prompt from what is on screen (BIOS, language, date/time prompts); returns the drive letter; `card_id` checks the test card's `POFOTEST <id>` line |
| `m.reset()` | soft reset; call `m.boot()` afterwards |
| `m.throttle(on=True, rate=None)` | speed at run time; `False` = as fast as possible |
| `m.keys` | `press("down", "enter")`, `combo("atari", "s")`, `type_text`, `type_line`, `release_all`; each returns once the machine is idle again |
| `m.wait_idle(timeout=4.0)` | emulated wait until the CPU stayed halted for 40 ms; True, or False on timeout (programs that busy-poll, e.g. a port, never halt: wait for their effect with `m.screen.wait*` instead) |
| `m.screen` | `read() -> Rows`, `wait(needle)`, `wait_any`, `wait_gone`, `wait_change`, `wait_prompt`, `expect(*needles, timeout)`, `lcd_graphics() -> Bitmap`, `wait_graphics(expected, region, timeout, step, source)`; `repr`/`print` draws the screen; timeouts raise `ScreenTimeout` / `GraphicsTimeout` |
| `m.memory` | `read`, `read_seg(seg, off, n)`, `write`, `vram`, `screenshot` |
| `m.perf` | `measure(...)`: see Measurements |
| `m.rom` | `fileserver_start`, `fileserver_exit`, `format_drive` |
| `m.lua(code)`, `m.eval(expr)`, `m.settle(s)` | Lua chunk -> printed lines, expression -> str, emulated wait; Lua errors raise `LuaError` |
| `m.run_dir`, `m.proc`, `m.ctl`, `m.alive()`, `m.wait()` | |

`Keys(m)`, `Screen(m)`, `Memory(m)`, `Rom(m)`, `Perf(m)` also work standalone.

Text that is on screen only briefly (a message shown while a key is
handled, gone before `press()` returns) is caught with `expect`: a
coroutine in MAME checks the text VRAM from the start of the block after
every write to it; at the end of the block it waits at most `timeout`
more emulated seconds, else raises `ScreenTimeout`.

```python
with m.screen.expect("Applied.", "Error") as s:
    m.keys.press("enter")
s.needle, s.t          # which one, emulated s from the start of the block
```

`Rows`: list of 8 text rows plus `.raw` (320 VRAM bytes), `raw_row(r)`,
`has`, `find`, `text()`, `box_extent(row, col)` (bottom-right corner of the
single/double box whose top-left corner is at `(row, col)`, or None).

`Mame()` / `launch()` options:

| option | values |
|---|---|
| `window` | `False` = `-video none` (default), `True` = window |
| `nvram` | `"fresh"`, `"keep"` (reuse `run_dir`), path to copy from |
| `card_a` | `None` (no card), `"keep"`, `"blank"` (unformatted), `"empty"` (formatted, no files), image path, list of files |
| `exp` | `"smartcable"`, `"pofo_bridge"`, ... (checked against `-listxml`) |
| `timeout` | wall-clock limit in s (Lua watchdog + kill), default 240; `None` = none |
| `hold` | on close wait for the user to close MAME |
| `ready_timeout` | wall s for the Lua server's first reply (default 15); a MAME that runs but stays silent (UI warning screen, bad ROMs) is killed with a clear error; a crashed MAME reports its exit code and the tail of `console.log` |
| `mame`, `rompath`, `extra_args`, `run_dir`, `run_base`, `cmd_timeout` | binary (`$MAME` or `mame`), ROM path, extra args, run dirs (default `./build/run`), per-command timeout |

Run directory: `cmd/` (command channel), `nvram/pofo/ccma_ram` (A: card),
`console.log` (MAME output), `ctl.log` (sent chunks and replies),
`pofotest.json`, `artifacts/`.

### Keyboard

The ASIC scans the matrix at 600 Hz, latches one change (make/break) and
raises the keyboard IRQ; a further change before the ROM read the latch
at 8000h overwrites it. So every key change waits for that read (make or
break, by bit 7), no fixed hold/gap times. Modifiers are pressed again
when the 8040h timestamp wraps (the ROM drops Shift there). `press` and
`combo` end with `wait_idle`; `type_text` waits for idle after every
character (the ROM key buffer holds 15 keys). Characters without a key
field (`*`, `'`, `"`, `_`) cannot be typed.

### Graphics LCD: `graphics`

`m.screen.lcd_graphics()` decodes the 1920 bytes of HD61830 display RAM
(240x64, display start address assumed 0). `decode(data, width=240,
height=64, msb_left=False)`: HD61830 RAM has the leftmost pixel in bit 0,
a RAM frame buffer (e.g. B000) usually in bit 7 (`msb_left=True`); with
`m.memory.read_seg(0xB000, 0, 1920)` a program's own buffer compares the
same way. `Bitmap`: `pixel(x, y)`, `crop(region)`, `to_ascii(region)`,
`save_png(path)`, `==`. `from_ascii(text)` builds expected images from
`#`/`.` art; `compare(got, expected, region=None)` returns None or a
readable side-by-side diff (`region = (x, y, w, h)`).

`m.screen.wait_graphics(expected, region=None, timeout=10.0, step=0.1,
source=None)` polls in emulated time like the text waits (independent of
HALT) until the image matches; `expected` is a `Bitmap`, ASCII art or
`callable(bitmap) -> bool`, `source` a `callable() -> Bitmap` (default
`lcd_graphics`). On timeout it raises `GraphicsTimeout` (`.bitmap`, the
message holds the diff).

```python
from pofotest.mame.graphics import compare, decode
assert compare(m.screen.lcd_graphics(), """
    .##.
    #..#
""", region=(10, 5, 4, 2)) is None
m.screen.wait_graphics("""
    .##.
    #..#
""", region=(10, 5, 4, 2), timeout=2.0,
    source=lambda: decode(m.memory.read_seg(0xB000, 0, 1920), msb_left=True))
```

### Measurements: `perf`

```python
with m.perf.measure(watch=[("io", 0x8010, 0x8011)], profile=True) as r:
    m.keys.press("enter")
latency = r.idle - r.first_key
```

The measurement runs in MAME in the background (a Lua coroutine of its
own), so the block may hold any API calls. At the end of the block it
waits until the CPU stayed halted for 40 ms, or with `quiet=s` until no
watched write for `s` (programs that never halt), at most `timeout`
(default 4) emulated seconds. Times are emulated seconds from the start
of the measurement; emulation also runs between commands, so use
`r.first_key` as the reference.

| `measure(...)` option | |
|---|---|
| `watch` | `[(space, lo, hi)]` write taps on the CPU, e.g. `("io", 0x8010, 0x8011)`, `("program", 0xB0000, 0xB0FFF)` |
| `profile`, `timeline` | sample CS:IP while the CPU runs; `timeline` keeps them in time order |
| `period` | sampling period (default 0.0005) |
| `quiet`, `timeout` | end conditions, see above |

| `Measurement` | |
|---|---|
| `end` | `"quiet"` (wins if both hold), `"idle"`, `"timeout"` |
| `idle` | start of the final 40 ms halt; None if the CPU was not idle |
| `keys`, `first_key` | `[(t, 1 = press / 0 = release)]` of every key change by `m.keys` |
| `writes` | per `watch` range `(first, last, count)`; `(None, None, 0)` without writes |
| `samples`, `timeline` | `{(cs, ip): n}`, `[(t, cs, ip)]` |

### Programs: `Runner`

`Runner(m, artifacts=None, drive="A")` types `<drive>:RUN <name>` and runs
exactly the name it gets (`"A"`, `"A.EXE"`, `"C:\\A.COM"`); build variants
are the project's business. `run(name)` returns the rows between
`BEGIN <name>` and `END <name>` (`.raw` = whole screen); also `start`,
`finish`, `wait`, `key`, `snap`, `ensure_prompt`.

### Cards: `card`

`card.build(path, files)` formatted FAT12 image (128 KiB);
`card.build_test_card(path, files)` adds `AUTOEXEC.BAT` (prints
`POFOTEST <id>`, id = sha1 of the files) and `RUN.BAT`, writes `<path>.id`
and returns the id; `card.read_id`, `card.ls`, `card.get`.

### Links: `smartcable`, `portbridge`

Both MAME devices accept one TCP client at a time.

- `smartcable.connect()`: `send_byte`, `recv_byte`, `watch_port_c`,
  `wait_port_c`, `recv_block` / `send_block` (ROM framing
  `A5 lo hi data chk`), `exchange`, `reset`, `stop`; `in_thread(fn)` helper.
- `portbridge.connect()`: raw i8255 ports, no protocol: `set_a/set_b/set_c`
  (what the Portfolio reads), `.a/.b/.c` (last written by the Portfolio),
  `wait_a/b/c(pred)` (level wait), `events()`. Port B: id reserved, not
  wired in MAME yet.

## MAME run modes

| mode | who starts MAME | state | use |
|---|---|---|---|
| `headless` (default) | pytest | fresh NVRAM + card | CI, normal runs |
| `window` | pytest | fresh | watch; `POFOTEST_HOLD=1` keeps it open |
| `attach` | you: `pofotest start` | whatever it is | debugging, repeated runs |

## CLI

```sh
pofotest start [--headless] [--boot] [--nvram fresh|keep|PATH]
               [--card none|blank|empty|keep|IMAGE] [--exp X] [--run-dir D] [FILES...]
                                   # window by default; prints the run dir, holds MAME
pofotest screen RUN_DIR
pofotest press RUN_DIR down enter
pofotest type RUN_DIR "dir a:"
pofotest lua RUN_DIR 'print(h.vram(40))'
pofotest card IMAGE FILE...        # test card + IMAGE.id
```

`pofotest` is `python -m pofotest`. Attach from Python:
`Mame().attach(RUN_DIR)`, from pytest: `POFOTEST_MODE=attach POFOTEST_ATTACH=RUN_DIR`.

## Hooking up a project

Makefile:

```make
POFOTEST ?= ../POFOTEST
include $(POFOTEST)/pofotest.mk
$(eval $(call pofotest_card,build/ccma_ram,$(COMS)))   # + build/ccma_ram.id
```

`make pofotest-venv` creates `.venv` with pytest and `pip install -e $(POFOTEST)`.

Test directory `conftest.py` (the plugin is not auto-loaded, so an old test
directory in the same venv is unaffected):

```python
pytest_plugins = ["pofotest.pytest_plugin"]
```

`pytest.ini` (comments on their own lines):

```ini
[pytest]
# image path, or: blank (unformatted) / empty (formatted, no files); unset = no card
pofotest_card = build/ccma_ram
# optional: boot unthrottled; every test using `mame` starts at real speed
pofotest_fast_boot = true
pofotest_exp = smartcable
```

| ini key | |
|---|---|
| `pofotest_card` | see above |
| `pofotest_card_id` | card id file (default `<card>.id`, image paths only) |
| `pofotest_exp` | MAME `-exp` option |
| `pofotest_fast_boot` | boot unthrottled (default false) |
| `pofotest_run_base` | run directories (default `build/run`) |
| `pofotest_timeout` | session wall-clock limit (default 240) |
| `pofotest_ready_timeout` | Lua server first reply limit (default 15) |
| `pofotest_mame_args` | extra MAME arguments |

| environment | |
|---|---|
| `POFOTEST_MODE` | `headless` (default), `window`, `attach` |
| `POFOTEST_ATTACH` | run dir for `attach` |
| `POFOTEST_HOLD=1` | window mode: leave MAME open after the session |
| `POFOTEST_KEEP_RUN=1` | keep NVRAM in the run dir |
| `POFOTEST_TIMEOUT`, `POFOTEST_READY_TIMEOUT` | override the ini values |
| `POFOTEST_LOCK_WAIT` | seconds to wait for a busy smartcable/bridge TCP port (600) |
| `MAME`, `MAME_ROMPATH` | binary (e.g. a patched build) and ROM path |

Fixtures: `pofo_cfg`, `mame` (session `Mame`, launched and booted),
`run_dir`, `artifacts`, `runner` (alias `com`), `run_com`, `smartcable`
(session connection, reset around each test), `portbridge`. Before every
test using `mame`, real speed is restored.

Markers: `pofo_exp(name)` (skip unless the session runs with `-exp name`),
`pofo_fresh` (skip in attach mode). If `MAME` has no `-exp <pofotest_exp>`,
the session runs without it and tests using `smartcable`/`portbridge`/
`pofo_exp` are skipped.

## Self-tests

```sh
make -f pofotest.mk pofotest-venv      # or any venv with pytest
.venv/bin/python -m pytest             # MAME tests skip without MAME + pofo ROMs
POFOTEST_STRESS=300 .venv/bin/python -m pytest tests/test_keys_stress.py
                                       # opt-in key injection stress test: types
                                       # at the prompt for 300 emulated s (~7 s)
```
