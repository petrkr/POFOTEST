"""Per-test files: screenshots, screen text, raw VRAM."""

import os


class Artifacts:
    def __init__(self, m, directory):
        self.m = m
        self.dir = directory
        os.makedirs(directory, exist_ok=True)
        self._n = {}

    def _next(self, kind, ext):
        self._n[kind] = self._n.get(kind, 0) + 1
        return os.path.join(self.dir, f"{kind}_{self._n[kind]}.{ext}")

    def path(self, name):
        return os.path.join(self.dir, name)

    def screenshot(self, name=None):
        p = self.path(name) if name else self._next("screenshot", "png")
        self.m.memory.screenshot(os.path.abspath(p))
        return p

    def save_vram(self, data, name=None):
        p = self.path(name) if name else self._next("vram", "bin")
        with open(p, "wb") as f:
            f.write(data)
        return p

    def dump_vram(self, name=None):
        return self.save_vram(self.m.memory.vram(), name)

    def save_text(self, rows, label="screen"):
        p = self.path(f"{label}.txt")
        with open(p, "w") as f:
            f.write("\n".join(rows) + "\n")
        return p

    def save_bytes(self, data, name):
        p = self.path(name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def snap(self, rows, label):
        """Screenshot + ``<label>.txt`` + VRAM of ``rows``."""
        self.screenshot()
        self.save_text(rows, label)
        self.save_vram(rows.raw)
