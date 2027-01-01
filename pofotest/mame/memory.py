"""Emulated memory access."""

from pofotest.mame.ctl import lua_str

#: main CPU device tag
CPU = ":u1"


class Memory:
    """Memory of a :class:`~pofotest.mame.mame.Mame`."""

    def __init__(self, m):
        self.m = m

    def read(self, addr, length, space="program", tag=CPU) -> bytes:
        return bytes.fromhex(self.m.eval(
            f"h.read({lua_str(tag)}, {lua_str(space)}, {int(addr)}, {int(length)})"))

    def write(self, addr, data: bytes, space="program", tag=CPU) -> None:
        self.m.lua(f"h.write({lua_str(tag)}, {lua_str(space)}, {int(addr)}, "
                   f"{lua_str(bytes(data).hex())})")

    def read_seg(self, seg, off, length, space="program", tag=CPU) -> bytes:
        """:meth:`read` at real-mode ``seg:off`` (``seg * 16 + off``)."""
        return self.read(int(seg) * 16 + int(off), length, space, tag)

    def vram(self, length=320) -> bytes:
        """HD61830 VRAM (device-local space; 320 B = 40x8 text)."""
        return bytes.fromhex(self.m.eval(f"h.vram({int(length)})"))

    def screenshot(self, path) -> None:
        """PNG of the emulated LCD (absolute path)."""
        self.m.lua(f"h.screenshot({lua_str(path)})")
