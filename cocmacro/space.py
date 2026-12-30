"""Turns positions on a 1920x1080 reference screen into positions on the real one.

The game pins its buttons to the nearest edge or corner. Their size depends on the device: on some emulators
they are 1.2 times bigger than the screen height alone would say, so `ui` is measured (see Screen.ui_size).
The map itself, with the bases and the drop points, always follows the screen height.
"""

from dataclasses import dataclass

REF_W, REF_H = 1920, 1080


@dataclass(frozen=True)
class Space:
    w: int
    h: int
    ui: float = 1.0

    @property
    def map(self) -> float:
        """Real pixels per reference pixel, for things on the map."""
        return self.h / REF_H

    @property
    def s(self) -> float:
        """The same for buttons, texts and windows."""
        return self.map * self.ui

    # An anchor is up to two letters: l, c or r, then t, c or b. What is missing follows from the position.
    def x(self, x: float, anchor: str | None = None) -> int:
        a = anchor[0] if anchor else "l" if x < REF_W / 3 else "r" if x > REF_W * 2 / 3 else "c"
        if a == "l":
            v = x * self.s
        elif a == "r":
            v = self.w - (REF_W - x) * self.s
        else:
            v = self.w / 2 + (x - REF_W / 2) * self.s
        return round(v)

    def y(self, y: float, anchor: str | None = None) -> int:
        a = anchor[1] if anchor and len(anchor) > 1 else "t" if y < REF_H / 3 else "b" if y > REF_H * 2 / 3 else "c"
        if a == "t":
            v = y * self.s
        elif a == "b":
            v = self.h - (REF_H - y) * self.s
        else:
            v = self.h / 2 + (y - REF_H / 2) * self.s
        return round(v)

    def in_list(self, x: float, y: float) -> bool:
        """On the resource list at the top right: its + buttons open the gem shop."""
        return x > self.x(1560) and y < 330 * self.s

    def pt(self, x: float, y: float, anchor: str | None = None) -> tuple[int, int]:
        return max(0, min(self.w - 1, self.x(x, anchor))), max(0, min(self.h - 1, self.y(y, anchor)))

    def box(self, x: float, y: float, w: float, h: float, anchor: str | None = None) -> tuple[int, int, int, int]:
        """(x0, y0, x1, y1) clipped to the screen."""
        mx, my = x + w / 2, y + h / 2                    # the middle decides what it is pinned to
        x0, y0 = self.x(mx, anchor) - w / 2 * self.s, self.y(my, anchor) - h / 2 * self.s
        x1, y1 = round(x0 + w * self.s), round(y0 + h * self.s)
        return max(0, round(x0)), max(0, round(y0)), min(self.w, x1), min(self.h, y1)
