"""Memory card images (FAT12, mtools).

The pofo ``ccma_ram`` card is 128 KiB. :func:`build_test_card` adds the
test protocol files:

- ``AUTOEXEC.BAT`` prints ``POFOTEST <id>`` (id = sha1 of the given files,
  8 hex digits) so a stale image is detected after boot
  (:func:`pofotest.boot.check_card_id`); it also suppresses the DOS
  date/time prompts.
- ``RUN.BAT`` wraps a program in ``BEGIN <name>`` / ``END <name>``
  (:mod:`pofotest.mame.run`).
"""

import hashlib
import os
import subprocess
import tempfile

SIZE_KB = 128


def _geometry(size_kb):
    sectors = size_kb * 2
    if sectors % 16:
        raise ValueError(f"card size {size_kb} KiB not a multiple of 8 KiB")
    # 2 heads x 8 sectors, 1 sector/cluster, 8 root dir sectors, 1 FAT
    return ["-t", str(sectors // 16), "-h", "2", "-n", "8", "-c", "1", "-r", "8", "-L", "1"]


def _items(files):
    """files: paths or (src, name_on_card) pairs."""
    for f in files:
        yield (f, os.path.basename(f)) if isinstance(f, (str, os.PathLike)) else tuple(f)


def build(path, files=(), size_kb=SIZE_KB, label="POFOTEST"):
    """Create a formatted FAT12 image at ``path`` holding ``files``."""
    with open(path, "wb") as f:
        f.truncate(size_kb * 1024)
    subprocess.run(["mformat", "-i", path, *_geometry(size_kb), "-v", label, "::"],
                   check=True, capture_output=True)
    for src, name in _items(files):
        subprocess.run(["mcopy", "-i", path, "-o", src, "::" + name],
                       check=True, capture_output=True)


def card_id(files) -> str:
    h = hashlib.sha1()
    for src, _ in _items(files):
        with open(src, "rb") as f:
            h.update(f.read())
    return h.hexdigest()[:8]


def autoexec_bat(cid, extra_lines=()):
    lines = ["@ECHO OFF", f"ECHO POFOTEST {cid}", *extra_lines]
    return "\r\n".join(lines) + "\r\n"


RUN_BAT = "@ECHO OFF\r\nCLS\r\nECHO BEGIN %1\r\n%1\r\nECHO END %1\r\n"


def build_test_card(path, files, size_kb=SIZE_KB, autoexec_extra=(), id_path=None):
    """Card with ``files`` + AUTOEXEC.BAT + RUN.BAT; returns the card id
    (also written to ``id_path``, default ``<path>.id``)."""
    files = list(_items(files))
    cid = card_id(files)
    with tempfile.TemporaryDirectory() as tmp:
        for name, text in (("AUTOEXEC.BAT", autoexec_bat(cid, autoexec_extra)),
                           ("RUN.BAT", RUN_BAT)):
            p = os.path.join(tmp, name)
            with open(p, "w", newline="") as f:
                f.write(text)
            files.append((p, name))
        build(path, files, size_kb)
    with open(id_path or path + ".id", "w") as f:
        f.write(cid + "\n")
    return cid


def read_id(path) -> str:
    """Card id stored next to an image by :func:`build_test_card`."""
    with open(path if path.endswith(".id") else path + ".id") as f:
        return f.read().strip()


def ls(path):
    """File names on an image (mdir -b)."""
    out = subprocess.run(["mdir", "-i", path, "-b", "::"], capture_output=True,
                         text=True, check=True).stdout
    return [l.strip().lstrip(":/").upper() for l in out.splitlines() if l.strip()]


def get(path, name) -> bytes:
    """Read a file from an image."""
    return subprocess.run(["mcopy", "-i", path, "::" + name, "-"], capture_output=True,
                          check=True).stdout
