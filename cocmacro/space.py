"""Turns positions on a 1920x1080 reference screen into positions on the real one.

The game scales its interface with the screen height and pins it to the nearest edge, so a
button 100 px from the right edge at 1080p is also "100 px" from the right edge at any size.
"""

from dataclasses import dataclass

REF_W, REF_H = 1920, 1080


@dataclass(frozen=True)
class Space:
    w: int
    h: int

    @property
    def s(self) -> float:
        return self.h / REF_H

    def x(self, x: float, anchor: str | None = None) -> int:
        if anchor is None:
            anchor = "l" if x < REF_W / 3 else "r" if x > REF_W * 2 / 3 else "c"
        if anchor == "l":
            v = x * self.s
        elif anchor == "r":
            v = self.w - (REF_W - x) * self.s
        else:
            v = self.w / 2 + (x - REF_W / 2) * self.s
        return round(v)

    def pt(self, x: float, y: float, anchor: str | None = None) -> tuple[int, int]:
        px, py = self.x(x, anchor), round(y * self.s)
        return max(0, min(self.w - 1, px)), max(0, min(self.h - 1, py))

    def box(self, x: float, y: float, w: float, h: float, anchor: str | None = None) -> tuple[int, int, int, int]:
        """(x0, y0, x1, y1) clipped to the screen."""
        if anchor is None:
            mid = x + w / 2
            anchor = "l" if mid < REF_W / 3 else "r" if mid > REF_W * 2 / 3 else "c"
        x0, y0 = self.x(x, anchor), round(y * self.s)
        x1, y1 = x0 + round(w * self.s), y0 + round(h * self.s)
        return max(0, x0), max(0, y0), min(self.w, x1), min(self.h, y1)
