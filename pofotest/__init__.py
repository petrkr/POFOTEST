"""POFOTEST: low-level tools for testing Atari Portfolio software.

Nothing here knows about any project protocol:

- :mod:`pofotest.mame.mame`   :class:`~pofotest.mame.mame.Mame`: launch/attach,
  boot, ``keys``, ``screen``, ``memory``, ``rom``
- :mod:`pofotest.mame.run`    :class:`~pofotest.mame.run.Runner` (a .COM through RUN.BAT)
- :mod:`pofotest.mame.artifacts` :class:`~pofotest.mame.artifacts.Artifacts`
  (per-test screenshots/dumps)
- :mod:`pofotest.mame`        other submodules: ``process``, ``ctl`` (Lua
  channel), ``keys``, ``screen``, ``memory``, ``rom``
- :mod:`pofotest.card`       FAT12 memory card images
- :mod:`pofotest.smartcable` client for ``-exp smartcable``
- :mod:`pofotest.portbridge` client for ``-exp pofo_bridge``
- :mod:`pofotest.cli`        ``python -m pofotest``
- :mod:`pofotest.pytest_plugin` fixtures and markers
"""

__version__ = "0.1.0"
