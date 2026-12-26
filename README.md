# POFOTEST - Atari Portfolio testing framework

Low-level tools for testing Atari Portfolio software in MAME (`pofo`).
A plain Python library first; the pytest plugin is a thin layer on top.
Standalone: knows nothing about any project protocol.

## Layout

```
pofotest/
  __init__.py      exports Mame
  mame/mame.py     Mame: launch/attach/close, boot, reset, lua/eval/settle
  mame/process.py  command line, hermetic dirs, NVRAM/card prep, 1-instance lock
  mame/ctl.py      Lua command channel (cmd_<n>.lua -> out), internal
  mame/lua/        server.lua (-autoboot_script), helpers.lua (keys, memory, VRAM, ...)
  mame/screen.py   Screen (m.screen): 40x8 from VRAM; wait/wait_any/wait_gone/wait_prompt/wait_change; Rows
  mame/keys.py     Keys (m.keys): press, combo, type_text/type_line
  mame/memory.py   Memory (m.memory): read/write, vram, screenshot
  mame/rom.py      Rom (m.rom): fileserver_start/exit, format_drive
  mame/run.py      Runner: run a program via RUN.BAT (BEGIN/END)
  mame/artifacts.py Artifacts: per-test screenshots/text/VRAM
  card.py          FAT12 card images (mtools), test card (AUTOEXEC id + RUN.BAT)
  smartcable.py    client for -exp smartcable (TCP 9997): bytes, Port C, ROM block framing
  portbridge.py    client for -exp pofo_bridge (TCP 9999): raw ports A/B/C
  cli.py           python -m pofotest start|screen|press|type|lua|card
  pytest_plugin.py fixtures + markers
pofotest.mk        make include: pofotest_card, pofotest-venv
tests/             self-tests (offline + MAME smoke tests)
```

Every waiting step polls the screen (in emulated time), no fixed delays.

## Library

```python
from pofotest import smartcable
from pofotest.mame.mame import Mame
from pofotest.mame.run import Runner

with Mame(window=True, card_a="build/ccma_ram", exp="smartcable") as m:
    m.boot(card_id="1a2b3c4d")
    rows = Runner(m).run("TTINY")
    m.keys.combo("atari", "s")
    print(m.screen)
    sc = smartcable.connect()
```

`Mame(...)` only stores configuration. `launch(**overrides)` starts MAME
(overrides last for that launch, e.g. `m.launch(nvram="keep")`), `attach(run_dir)`
connects to a running instance (one client at a time), `close()` exits/detaches;
`launch()` may be called again afterwards. `with Mame(...)` launches if not
running and closes on exit.

| member | |
|---|---|
| `m.boot(language, date, time, card_id, timeout, trace)` | boot to the DOS prompt, returns drive letter |
| `m.reset()` | soft reset; call `m.boot()` afterwards |
| `m.throttle(on=True, rate=None)` | speed at run time; MAME always starts at real speed, `throttle(False)` = as fast as possible |
| `m.keys` | `press`, `combo`, `type_text`, `type_line`, `release_all` |
| `m.screen` | `read`, `wait`, `wait_any`, `wait_gone`, `wait_change`, `wait_prompt`; `print(m.screen)` |
| `m.memory` | `read`, `write`, `vram`, `screenshot` |
| `m.rom` | `fileserver_start`, `fileserver_exit`, `format_drive` |
| `m.lua(code)`, `m.eval(expr)`, `m.settle(s)` | Lua chunk -> lines, expression -> str, emulated wait |
| `m.run_dir`, `m.proc`, `m.ctl`, `m.alive()`, `m.wait()` | |

`Keys(m)`, `Screen(m)`, `Memory(m)`, `Rom(m)` also work standalone.

`Mame()` / `launch()` options:

| option | values |
|---|---|
| `window` | `False` = `-video none` (default), `True` = window |
| `nvram` | `"fresh"`, `"keep"` (reuse `run_dir`), path to copy from |
| `card_a` | `None` (no card), `"keep"`, `"blank"` (unformatted), `"empty"` (formatted), image path, list of files |
| `exp` | `"smartcable"`, `"pofo_bridge"`, ... (checked against `-listxml`) |
| `timeout` | wall-clock limit (Lua watchdog + kill); `None` = none |
| `hold` | on close wait for the user to close MAME |
| `ready_timeout` | wall s for the Lua server's first reply (default 15); MAME running but silent (UI warning screen, bad ROMs) is killed with a clear error |
| `mame`, `rompath`, `extra_args`, `run_dir`, `run_base`, `cmd_timeout` | binary, ROM path, extra args, run dirs, per-command timeout |

## MAME run modes

| mode | who starts MAME | state | use |
|---|---|---|---|
| `headless` (default) | pytest | fresh NVRAM + card | CI, normal runs |
| `window` | pytest | fresh | watch; `POFOTEST_HOLD=1` keeps it open |
| `attach` | you: `pofotest start` | whatever it is | debugging, repeated runs |

```sh
pofotest start --boot build/X.COM        # window; prints the run dir
pofotest screen RUN_DIR
pofotest press RUN_DIR down enter
POFOTEST_MODE=attach POFOTEST_ATTACH=RUN_DIR pytest
```

Only one pofotest MAME runs at a time (`$XDG_RUNTIME_DIR/pofotest.lock`).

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

`pytest.ini`:

```ini
[pytest]
# image path, or: blank (unformatted) / empty (formatted, no files)
pofotest_card = build/ccma_ram
# optional: boot unthrottled; every test using `mame` starts at real speed
pofotest_fast_boot = true
pofotest_exp = smartcable
```

Fixtures: `pofo_cfg`, `mame` (launched + booted `Mame`), `run_dir`, `artifacts`,
`runner` (alias `com`), `run_com`, `smartcable`, `portbridge`.
Markers: `pofo_exp(name)`, `pofo_fresh`. Environment: see
`pofotest/pytest_plugin.py`.

If `MAME` has no `-exp <pofotest_exp>`, the session runs without it and
tests using `smartcable`/`portbridge`/`pofo_exp` are skipped.

## Self-tests

```sh
make -f pofotest.mk pofotest-venv      # or any venv with pytest
.venv/bin/python -m pytest             # MAME tests skip without MAME + pofo ROMs
```
