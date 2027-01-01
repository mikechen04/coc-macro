"""Reads the screen: text (OCR), numbers, colours, troop cards, and pictures you taught it.

Buttons are found by their words, not by saved pictures, so any screen size works and small
visual changes in the game do not break it. The game must be set to English.
"""

import collections
import difflib
import hashlib
import logging
import os
import re
import sys
import threading
import time
from dataclasses import dataclass, replace

import cv2
import numpy as np

from .space import Space

log = logging.getLogger("coc")
OCR_THREADS = min(6, max(2, (os.cpu_count() or 4) // 2))      # leaves the PC usable
SMALLEST = 64                                            # smaller pieces are enlarged before looking for words
_LOOKALIKE = str.maketrans({"O": "0", "o": "0", "Q": "0", "D": "0", "l": "1", "I": "1", "|": "1", "i": "1",
                            "S": "5", "s": "5", "B": "8", "Z": "2", "z": "2", "G": "6", "g": "9"})


def key(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def to_number(text):
    """'1 234 567' -> 1234567. None when it is not a number."""
    t = re.sub(r"[\s.,'’]", "", text)
    if not t or sum(c.isdigit() for c in t) < len(t) / 2:
        return None
    t = t.translate(_LOOKALIKE)
    return int(t) if t.isdigit() else None


@dataclass
class Text:
    raw: str
    x: int
    y: int
    w: int
    h: int
    score: float = 1.0

    @property
    def key(self):
        return key(self.raw)

    @property
    def cx(self):
        return self.x + self.w // 2

    @property
    def cy(self):
        return self.y + self.h // 2


class Reader:
    """One shared OCR engine (loading it takes a second or two, so it is loaded once)."""

    _engine, _lock = None, threading.Lock()
    _seen = collections.OrderedDict()                    # the last pictures: windows stand still
    engine = "onnxruntime"                               # or OpenVINO, for the log
    spent = [0, 0.0]                                     # how many pictures were read, and the seconds that took

    def read(self, img, shrink=1.0):
        """The words on a picture. shrink: finding words is the slow part, and works as well on a smaller copy. What
        they say is always read from the full picture."""
        begin = time.perf_counter()
        name = hashlib.blake2b(np.ascontiguousarray(img), digest_size=16).digest(), img.shape, shrink
        with Reader._lock:
            if name in Reader._seen:
                Reader._seen.move_to_end(name)
            else:
                Reader._seen[name] = self._read(img, shrink)
                if len(Reader._seen) > 60:
                    Reader._seen.popitem(last=False)
            out = Reader._seen[name]
        Reader.spent[0] += 1
        Reader.spent[1] += time.perf_counter() - begin
        return [replace(t) for t in out]

    def ready(self):
        with Reader._lock:
            if Reader._engine is None:
                Reader._engine = self._faster()

    def _read(self, img, shrink):
        if Reader._engine is None:
            Reader._engine = self._faster()
        return self._look(Reader._engine, img, shrink)

    @staticmethod
    def _load(kind):
        """The two halves of the text reader (finding words, spelling them), run by onnxruntime or by OpenVINO."""
        from rapidocr import EngineType, RapidOCR
        params = {"Global.log_level": "critical", "EngineConfig.onnxruntime.intra_op_num_threads": OCR_THREADS}
        if kind == "openvino":
            sys.modules.setdefault("openvino_telemetry", None)       # it would report to Google Analytics. OpenVINO runs without it
            params |= {"Det.engine_type": EngineType.OPENVINO, "Rec.engine_type": EngineType.OPENVINO,
                       "EngineConfig.openvino.inference_num_threads": OCR_THREADS}
        e = RapidOCR(params=params)
        find, spell = e._load_det_model(), e._load_rec_model()
        find.limit_side_len = 1                          # else every small piece is blown up to 736 pixels first
        return find, spell, e.crop_text_regions

    def _faster(self):
        """Both programs read the same with the same model, but which one is faster depends on the processor. So both
        read a made-up screen, and the faster one stays."""
        usual = self._load("onnxruntime")
        try:
            other = self._load("openvino")
            page = np.full((900, 1600, 3), (70, 120, 90), np.uint8)
            for i in range(12):
                cv2.putText(page, f"Gold {i}23 456", (60 + i % 3 * 520, 120 + i // 3 * 220), cv2.FONT_HERSHEY_DUPLEX, 1.2, (255, 255, 255), 2)
            pieces = (page, 0.64), (page[:300, :800], 1.0), (page[250:450, 500:1100], 1.0)
            took = []
            for engine in (usual, other):
                for _ in range(2):                       # the first round only warms up
                    begin = time.perf_counter()
                    words = [[t.raw for t in self._look(engine, img, shrink)] for img, shrink in pieces]
                    spent = time.perf_counter() - begin
                took.append((spent, words))
            log.debug("Reading a test screen: %.2f s with onnxruntime, %.2f s with OpenVINO", took[0][0], took[1][0])
            if took[1][1] == took[0][1] and took[1][0] < took[0][0] * 0.9:
                Reader.engine = "OpenVINO"
                return other
        except Exception as e:                           # not installed, or this processor cannot run it
            log.debug("OpenVINO does not work here: %s", e)
        return usual

    @staticmethod
    def _look(engine, img, shrink):
        from rapidocr.ch_ppocr_rec import TextRecInput
        find, spell, cut = engine
        h, w = img.shape[:2]
        if min(h, w) < 4:
            return []
        if w > 9 * h:                                    # a thin strip needs some room around it
            img = cv2.copyMakeBorder(img, 0, w // 9 + 1 - h, 0, 0, cv2.BORDER_REPLICATE)
        f = max(shrink, SMALLEST / min(img.shape[:2]))
        small = img if f == 1 else cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_LINEAR)
        found = find(small)
        if found.boxes is None or not len(found.boxes):
            return []
        boxes = (np.asarray(found.boxes) / f).astype(np.float32)
        said = spell(TextRecInput(img=cut(img, boxes)))
        out = []
        for box, txt, score in zip(boxes, said.txts or [], said.scores or []):
            if score >= 0.5 and txt.strip():
                (x0, y0), (x1, y1) = box.min(axis=0), box.max(axis=0)
                out.append(Text(txt, int(x0), int(y0), int(x1 - x0), int(y1 - y0), float(score)))
        return out


reader = Reader()


class Screen:
    """One screenshot with its text. Positions are real pixels."""

    FIND_HEIGHT = 576                                    # words are looked for on a copy of this height

    def __init__(self, img, texts=None, ui=1.0, known=None):
        self.img, self.known = img, known                # known: buttons seen before, see Known
        self.h, self.w = img.shape[:2]
        self.space = Space(self.w, self.h, ui)
        self._texts, self._parts = texts, {}

    @property
    def texts(self):
        if self._texts is None:
            self._texts = reader.read(self.img, min(1.0, self.FIND_HEIGHT / self.h))
        return self._texts

    def add(self, texts):
        self._texts = self.texts + texts
        self.__dict__.pop("_all", None)

    # --- words
    def find(self, *labels, box=None):
        """First text matching any label. Short labels must match exactly, long ones may be a bit off."""
        texts = self.near(box) if box else self.texts
        for label in labels:
            for t in texts:
                if box and not (box[0] <= t.cx <= box[2] and box[1] <= t.cy <= box[3]):
                    continue
                if self.same(t, label):
                    return t
        return None

    def near(self, box):
        """The words in and around a box. Reads only that piece, unless the whole screen was read already."""
        x0, y0, x1, y1 = box
        if self._texts is not None or (x1 - x0) * (y1 - y0) > 0.4 * self.w * self.h:
            return self.texts
        if box not in self._parts:
            m = int(40 * self.space.s)                   # room for words that stick out
            self._parts[box] = self.region((max(0, x0 - m), max(0, y0 - m), min(self.w, x1 + m), min(self.h, y1 + m)),
                                           max(1.0, 1080 / self.h))
        return self._parts[box]

    @staticmethod
    def same(t, label):
        k, want = t.key, key(label)
        return k == want or bool(len(want) >= 5 and k and abs(len(k) - len(want)) <= 2
                                 and difflib.SequenceMatcher(None, k, want).ratio() >= 0.82)

    def says(self, *phrases):
        """True if any phrase appears anywhere, also when it is split over two lines."""
        if not hasattr(self, "_all"):
            self._all = "|".join(t.key for t in self.texts)
            self._joined = key(" ".join(t.raw for t in self.texts))
        return any(key(p) in self._all or key(p) in self._joined for p in phrases)

    def region(self, box, scale=1.0):
        x0, y0, x1, y1 = box
        crop = self.img[y0:y1, x0:x1]
        if crop.size == 0:
            return []
        if scale != 1.0:
            crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        return [Text(t.raw, int(t.x / scale) + x0, int(t.y / scale) + y0, int(t.w / scale), int(t.h / scale), t.score)
                for t in reader.read(crop)]

    def numbers(self, box, texts=None):
        """Numbers inside a box, top to bottom: [(y, value)]. Pieces on one line are joined, starting at the
        right. A piece far to the left is something else, like the level sign of a building behind the counter."""
        scale = max(1.0, 1080 / self.h)
        lines = []
        for t in sorted(self.region(box, scale) if texts is None else texts, key=lambda t: t.cy):
            if lines and abs(lines[-1][0].cy - t.cy) < 14 * self.space.s:
                lines[-1].append(t)
            else:
                lines.append([t])
        out = []
        for ln in lines:
            ln.sort(key=lambda t: -t.x)
            keep = ln[:1]
            for t in ln[1:]:
                if keep[-1].x - (t.x + t.w) > 45 * self.space.s:
                    break
                keep.append(t)
            ln = keep
            v = to_number("".join(t.raw for t in reversed(ln)))
            if v is not None:
                out.append((sum(t.cy for t in ln) // len(ln), v))
        return out

    # --- colours
    def patch(self, box):
        x0, y0, x1, y1 = box
        return self.img[max(0, y0):y1, max(0, x0):x1]

    def dimmed(self, t):
        """True if the text's white letters are darkened: a window lies on top of them."""
        p = self.patch((t.x, t.y, t.x + t.w, t.y + t.h))
        return p.size == 0 or float(np.percentile(p.min(axis=2), 95)) < 190

    def close_button(self):
        """The red X of a window (the one nearest the top right), as (x, y)."""
        hsv = cv2.cvtColor(self.img, cv2.COLOR_BGR2HSV)
        red = (((hsv[..., 0] < 8) | (hsv[..., 0] > 172)) & (hsv[..., 1] > 130) & (hsv[..., 2] > 150)).astype(np.uint8)
        red = cv2.morphologyEx(red, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        n, _, st, _ = cv2.connectedComponentsWithStats(red, 8)
        s, best = self.space.s, None
        for x, y, w, h, area in st[1:n]:
            if not (34 * s <= w <= 105 * s and 34 * s <= h <= 105 * s and 0.75 <= w / h <= 1.35):
                continue
            if area < 0.45 * w * h or y > self.h * 0.6:
                continue
            mid = self.patch((x + w // 4, y + h // 4, x + 3 * w // 4, y + 3 * h // 4))
            white = float((mid.min(axis=2) > 200).mean())
            if 0.12 <= white <= 0.75 and (best is None or x - y > best[0]):
                best = (x - y, (int(x + w // 2), int(y + h // 2)))
        return best[1] if best else None

    def list_rows(self):
        """(rows, pluses, size) of the resource list: the middle heights of its rows, those of its green + buttons, and
        how big it is drawn on this screen. The rows are 62.4 apart and the first one is 48 from the top. What does not
        fit in there is something else, like a tree that looks like a +. size is None without two rows that fit."""
        green = self.plus_buttons()
        plus = [y for y, _ in green]
        seen = [y for y, _ in self.numbers(self.space.box(1590, 20, 260, 240, "r"))]
        best = ([], None)
        for ys in (plus + seen, seen, plus):             # a + is found to the pixel, a number is not: so it goes first
            for y in ys:
                for k in range(5):
                    f = y / (48 + 62.4 * k)
                    if not 0.72 < f / self.space.map < 1.55:
                        continue
                    fit = {}
                    for v in ys:
                        n = round((v / f - 48) / 62.4)
                        if 0 <= n <= 4 and abs(v - f * (48 + 62.4 * n)) < 6 * f:
                            fit.setdefault(n, v)
                    off = sum(abs(v - f * (48 + 62.4 * n)) for n, v in fit.items()) / f
                    if len(fit) > 1 and (len(fit), -off) > (len(best[0]), -(best[1] or (0, 0))[1]):
                        at = [48 + 62.4 * n for n in fit]
                        best = (fit, (sum(v * a for v, a in zip(fit.values(), at)) / sum(a * a for a in at), off))
        if not best[1]:
            return [], [], None
        rows, size = sorted(best[0].values()), best[1][0]
        plus = [(y, x) for y, x in green if y in rows]   # they stand exactly below each other
        if len(plus) > 1 and any(abs(x - plus[0][1]) > 14 * size for _, x in plus):
            rows, plus = [y for y in rows if y not in [p for p, _ in plus]], []
        return rows, [y for y, _ in plus], size

    def ui_size(self):
        """How big the game draws its buttons, compared to the screen height, or None. Measured in the village
        from the resource list."""
        size = self.list_rows()[2]
        if size:
            ui = size / self.space.map
        else:                                            # or from how far Battle and Build are from their corners
            left = self.find("Battle", "Attack!", box=(0, int(self.h * 0.75), int(self.w * 0.2), self.h))
            right = self.find("Build", box=(int(self.w * 0.8), int(self.h * 0.75), self.w, self.h))
            if not left or not right:
                return None
            sides = [left.cx / (105 * self.space.map), (self.w - right.cx) / (105 * self.space.map)]
            if abs(sides[0] - sides[1]) > 0.1 or not 0.7 < sum(sides) / 2 < 1.6:
                return None
            ui = sum(sides) / 2
        return 1.0 if abs(ui - 1) < 0.05 else round(ui, 3)

    def plus_buttons(self):
        """Heights of the green + buttons in the resource list: next to the gems, and the shield below them.
        Returns [(y, x)]. A number on grass can look like one, so list_rows checks where they stand."""
        s, y0 = self.space.s, int(140 * self.space.s)
        x0 = self.space.x(1480)
        hsv = cv2.cvtColor(self.img[y0:int(400 * s), x0:self.space.x(1720)], cv2.COLOR_BGR2HSV)
        h, sat, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
        def share(mask, size):
            k = max(3, int(size * s))
            return cv2.boxFilter(mask.astype(np.float32), -1, (k, k), borderType=cv2.BORDER_CONSTANT)
        green = share((h >= 38) & (h <= 80) & (sat > 120) & (v > 110), 40)
        white = share((sat < 70) & (v > 190), 18)                    # the + itself
        score, out, r = np.where((green > 0.5) & (white > 0.35), green + white, 0), [], int(30 * s)
        while score.max() > 0:
            y, x = np.unravel_index(score.argmax(), score.shape)
            out.append((int(y + y0), int(x)))
            score[max(0, y - r):y + r, max(0, x - r):x + r] = 0
        return sorted((y, x + x0) for y, x in out)

    def price_colour(self, box, kinds=("gold", "elixir", "gems")):
        """One of kinds or None, from the coin/drop/gem drawn next to a price. Grass looks like a gem."""
        p = self.patch(box)
        if p.size == 0:
            return None
        hsv = cv2.cvtColor(p, cv2.COLOR_BGR2HSV).reshape(-1, 3).astype(int)
        h, s, v = hsv[:, 0], hsv[:, 1], hsv[:, 2]
        n = {"gold": ((h >= 18) & (h <= 34) & (s > 150) & (v > 170)).sum(),
             "elixir": ((h >= 135) & (h <= 170) & (s > 90) & (v > 90)).sum(),
             "gems": ((h >= 36) & (h <= 80) & (s > 110) & (v > 100)).sum()}
        n = {k: n[k] for k in kinds}
        best = max(n, key=n.get)
        rest = sorted(n.values())[-2]
        return best if n[best] >= 20 * self.space.s ** 2 and n[best] > 1.6 * rest else None

    def has_gem(self, box):
        """True if a gem icon may be on a green button. The gem's light facets are yellower than the button."""
        p = self.patch(box)
        if p.size == 0:
            return False
        hsv = cv2.cvtColor(p, cv2.COLOR_BGR2HSV).astype(int)
        gem = (hsv[..., 0] >= 33) & (hsv[..., 0] <= 40) & (hsv[..., 1] > 100) & (hsv[..., 2] > 140)
        return int(gem.sum()) > 25 * self.space.s ** 2

    def storage_share(self, row):
        """How full a storage bar is (0 to 1), or None. row 0 = gold, 1 = elixir, 2 = dark elixir.
        The bar fills from the right, where its icon is. Below a quarter or so the icon hides it, which is given as 0.1."""
        sp, s = self.space, self.space.s
        left, right = sp.x(1650 if row == 2 else 1568), sp.x(1903)
        y0 = int((20 + 62 * row) * s)
        hsv = cv2.cvtColor(self.img[y0:y0 + int(60 * s), left:sp.x(1830)], cv2.COLOR_BGR2HSV).astype(int)
        h, sat, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
        on = [(h >= 18) & (h <= 34) & (sat > 140) & (v > 160), (h >= 126) & (h <= 170) & (sat > 90) & (v > 130),
              (h >= 115) & (h <= 160) & (sat > 60) & (v < 110) & (v > 15)][row]
        best = 0
        for line in on:                                  # the longest run from the right on any pixel row
            off = np.flatnonzero(~line[::-1])
            gaps = off[:-3][off[3:] - off[:-3] == 3] if len(off) > 3 else off[:0]     # 4 other pixels in a row
            best = max(best, int(gaps[0]) if len(gaps) else len(line))
        if best < 12 * s:                                # an empty one still has its black frame: two lines, 43 apart
            dark = (v[:, int(12 * s):] < 40).mean(axis=1) > 0.9
            inside = v[int(14 * s):int(46 * s)].mean()
            lines = np.flatnonzero(dark)
            framed = len(lines) > 1 and 36 * s < lines[-1] - lines[0] < 52 * s and dark.sum() < 14 * s and inside > 45
            return 0.1 if framed else None
        return min(1.0, (best + right - sp.x(1830)) / (right - left))

    # --- the troop bar
    def cards(self):
        """Middle x of each troop card. Cards have strong vertical edges and are about 108 px wide."""
        s = self.space.s
        y0, y1 = self.space.y(945), self.space.y(1060)
        gray = cv2.cvtColor(self.img[y0:y1], cv2.COLOR_BGR2GRAY).astype(np.float32)
        edge = (np.abs(cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)) > 60).mean(axis=0)
        strong = edge > 0.6
        edges, start = [], None
        for x, on in enumerate(np.append(strong, False)):
            if on and start is None:
                start = x
            elif not on and start is not None:
                edges.append((start + x - 1) / 2)
                start = None

        def pairs_of(low, high):
            out, i = [], 0
            while i < len(edges):
                right = next((e for e in edges[i + 1:] if low <= e - edges[i] <= high), None)
                if right is None:
                    i += 1
                    continue
                out.append((edges[i], right))
                i = next(j for j, e in enumerate(edges) if e >= right - 1)
                if edges[i] == right and i + 1 < len(edges) and edges[i + 1] - right < 20 * s:
                    i += 1                               # skip the gap to the next card
            return out
        found = pairs_of(96 * s, 122 * s)
        if len(found) > 2:                               # all cards are equally wide, and lines in a drawing are not
            wide = float(np.median([b - a for a, b in found]))
            same = pairs_of(wide - 4 * s, wide + 4 * s)
            found = same if len(same) >= len(found) else found
        out = [round((a + b) / 2) for a, b in found]
        for a, b in zip(out, out[1:]):                   # a hole as wide as one card: look again, less strictly
            if 205 * s < b - a < 290 * s:
                near = [x for x in range(int(a + 45 * s), int(b - 45 * s)) if edge[x] > 0.5]
                pairs = [(x + y) / 2 for x in near for y in near if 98 * s <= y - x <= 122 * s]
                if pairs:
                    out.append(round(min(pairs, key=lambda c: abs(c - (a + b) / 2))))
        return [x for x in sorted(out) if not self._empty_slot(x)]

    def bar_size(self):
        """How big the game draws its buttons, measured on the troop bar itself, or None if the size in use finds all
        cards. Cards are found from a size a little below the real one up to a good deal above it."""
        found = {ui: len(Screen(self.img, ui=ui).cards()) for ui in (round(0.85 + 0.03 * i, 2) for i in range(20))}
        most = max(found.values())
        if most < 2 or len(self.cards()) >= most - (most > 6):
            return None
        return round(1.04 * min(ui for ui, n in found.items() if n == most), 2)

    def _empty_slot(self, cx):
        """The dashed outlines after the last card: no coloured rim at the bottom, or dark with no picture inside."""
        s = self.space.s
        # Two looks: real cards end at about 1066, so with a slightly wrong button size the lower one is already below them.
        rims = [self.patch((int(cx - 40 * s), self.space.y(y), int(cx + 40 * s), self.space.y(y + 6))) for y in (1054, 1064)]
        if all(r.size and float(r.max(axis=2).mean()) < 90 for r in rims) and not self.card_used(cx):     # the map shows through
            return True
        x0, y0, x1, y1 = self.card_box(cx)
        dx, dy = (x1 - x0) // 5, (y1 - y0) // 5
        p = self.patch((x0 + dx, y0 + dy, x1 - dx, y1 - dy))
        return p.size > 0 and float(p.max(axis=2).mean()) < 75 and float(cv2.cvtColor(p, cv2.COLOR_BGR2GRAY).std()) < 16

    def card_box(self, cx):
        s = self.space.s
        return int(cx - 46 * s), self.space.y(955), int(cx + 46 * s), self.space.y(1050)

    def card_used(self, cx):
        """Cards with nothing left turn grey."""
        p = self.patch(self.card_box(cx))
        return p.size == 0 or float(cv2.cvtColor(p, cv2.COLOR_BGR2HSV)[..., 1].mean()) < 28

    def health_bar(self, cx):
        """The green health bar on a hero's card, as (y, left, right). Looked for right after the hero is
        dropped, while the bar is still full, so its exact place does not have to be known. None if not seen."""
        s = self.space.s
        x0, x1 = max(0, int(cx - 70 * s)), min(self.w, int(cx + 70 * s))
        y0 = self.space.y(860)                           # real bars sit at the card's top edge, and a hero's card is raised
        part = self.img[y0:self.space.y(1078), x0:x1]
        if part.size == 0:                               # past the edge of the screen
            return None
        hsv = cv2.cvtColor(part, cv2.COLOR_BGR2HSV)
        sat, val = hsv[..., 1], hsv[..., 2]              # a white shine runs over the card when the hero lands
        green = (hsv[..., 0] >= 38) & (hsv[..., 0] <= 85) & ((sat > 120) & (val > 110) | (sat > 60) & (val > 215))
        rows = []
        for i, line in enumerate(green):
            edge = np.flatnonzero(np.diff(np.concatenate([[0], line.astype(np.int8), [0]])))
            runs = edge.reshape(-1, 2)
            if len(runs):
                a, b = max(runs, key=lambda r: r[1] - r[0])
                # Grass runs past the card on both sides; a bar does not.
                if 60 * s <= b - a <= 116 * s and abs((a + b) / 2 + x0 - cx) < 14 * s:
                    rows.append((i, a, b))
        best = None
        while rows:
            band = [rows.pop(0)]
            while rows and rows[0][0] == band[-1][0] + 1:
                band.append(rows.pop(0))
            if 3 * s <= len(band) <= 34 * s and (best is None or len(band) > len(best)):
                best = band
        if not best:
            return None
        i, a, b = best[len(best) // 2]
        return y0 + i, x0 + int(a), x0 + int(b)

    def health(self, bar):
        """How full a bar found by health_bar is now, 0 to 1. The bar turns yellow and red as it empties."""
        y, a, b = bar
        hsv = cv2.cvtColor(self.img[y:y + 1, a:b], cv2.COLOR_BGR2HSV)[0]
        h = hsv[:, 0]
        on = ((h <= 85) | (h >= 172)) & (hsv[:, 1] > 110) & (hsv[:, 2] > 110)
        off = np.flatnonzero(~on)
        return float((off[0] if len(off) else len(on)) / len(on))

    def card_counts(self, xs, careful=False):
        """{card x: number} for the cards that show 'x12'. careful = also reads the whole screen, then the cards
        without a number one by one, because small numbers are easily missed in a long strip."""
        s = self.space.s
        out = {}
        if not xs:
            return out
        texts = self.region((max(0, int(xs[0] - 70 * s)), self.space.y(900), min(self.w, int(xs[-1] + 70 * s)),
                             self.space.y(972)), max(1.5, 1620 / self.h))

        def take(texts):
            for t in texts:
                m = re.fullmatch(r"[x×X*]?\s*([0-9OoIlSB]{1,3})", t.raw.strip()) or re.fullmatch(r"(\d{1,3})\s*[x×X]", t.raw.strip())
                n = to_number(m.group(1)) if m else None
                cx = min(xs, key=lambda c: abs(c - t.cx))
                if n and abs(cx - t.cx) < 62 * s:
                    out.setdefault(cx, n)
        take(texts)
        if careful:
            take(t for t in self.texts if self.space.y(900) < t.cy < self.space.y(965) and re.search(r"^[x×X*]|\d\s*[x×X]$", t.raw.strip()))
            for x in xs:
                if x not in out:
                    top = self.region((max(0, int(x - 58 * s)), self.space.y(908), int(x + 62 * s), self.space.y(966)),
                                      max(2.5, 2700 / self.h))
                    take(t for t in top if re.search(r"^[x×X*]|\d\s*[x×X]$", t.raw.strip()))
            if self.h < 700:                             # so small that a card's edge can look like a 1
                out = {x: n for x, n in out.items() if n > 1 or self.count_of(x) == 1}
        return out

    def count_of(self, x):
        """The number on one card, or None."""
        s = self.space.s
        top = self.region((max(0, int(x - 58 * s)), self.space.y(908), int(x + 62 * s), self.space.y(966)),
                          max(2.5, 2700 / self.h))
        for t in top:
            m = re.fullmatch(r"[x×X*]\s*([0-9OoIlSB]{1,3})", t.raw.strip()) or re.fullmatch(r"(\d{1,3})\s*[x×X]", t.raw.strip())
            if m:
                return to_number(m.group(1))
        return None

    def is_siege(self, cx):
        """Siege machines have a plain teal card. Heroes have a purple one, and neither has a number."""
        s = self.space.s
        p = self.patch((int(cx - 44 * s), self.space.y(925), int(cx + 44 * s), self.space.y(945)))
        if p.size == 0:
            return False
        hsv = cv2.cvtColor(p, cv2.COLOR_BGR2HSV)
        return float(((hsv[..., 0] > 84) & (hsv[..., 0] < 101) & (hsv[..., 1] > 100)).mean()) > 0.4

    # --- collectors
    def bubbles(self):
        """Full collectors show a small pale bubble with a coin or drop in it.
        Returns {'gold': (x, y), 'elixir': ..., 'dark': ...}, at most one of each: one tap collects
        every collector of that kind."""
        s = self.space.map
        hsv = cv2.cvtColor(self.img, cv2.COLOR_BGR2HSV)
        h, sat, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
        pale, ink = (sat < 105) & (v > 160) & (h >= 15) & (h <= 45), v < 95       # the bubble, its black outlines
        kinds = {"gold": (h >= 20) & (h <= 32) & (sat > 170) & (v > 190),
                 "elixir": (h >= 128) & (h <= 168) & (sat > 140) & (v > 110),
                 "dark": (v < 85) & (sat < 150)}
        x_lo, x_hi = self.space.x(150), self.space.x(1660)
        out = {}
        for name, mask in kinds.items():
            n, _, st, mid = cv2.connectedComponentsWithStats(mask.astype(np.uint8), 8)
            best = None
            for (x, y, w, hh, area), (mx, my) in zip(st[1:n], mid[1:n]):
                if not (15 * s <= w <= 42 * s and 17 * s <= hh <= 44 * s) or area < 0.4 * w * hh:
                    continue
                low = 1010 if self.space.x(520) < mx < self.space.x(1500) else 880     # buttons in both corners
                if not (x_lo < mx < x_hi and 90 * s < my < self.space.y(low)) or self.space.in_list(mx, my):
                    continue
                m = max(3, int(7 * s))
                x0, y0, x1, y1 = max(0, x - m), max(0, y - m), x + w + m, y + hh + m
                ring = np.ones((y1 - y0, x1 - x0), bool)
                ring[y - y0:y - y0 + hh, x - x0:x - x0 + w] = False
                area_pale, area_ink = pale[y0:y1, x0:x1], ink[y0:y1, x0:x1]
                ring = ring[:area_pale.shape[0], :area_pale.shape[1]]
                paper = ring & ~area_ink
                share = float(area_pale[paper].mean()) if paper.sum() > 0.35 * ring.sum() else 0.0
                if share > 0.7 and (best is None or share > best[0]):
                    best = (share, (int(mx), int(my)))
            if best:
                out[name] = best[1]
        return out

    def deploy_line(self):
        """Hull of the thin red no-deploy line drawn around a base, or None."""
        b, g, r = (self.img[..., i].astype(np.int16) for i in range(3))
        m = ((r > 95) & (r - g > 38) & (r - b > 42) & (g < 120)).astype(np.uint8)
        s = self.space.map
        m[:self.space.y(110)] = 0
        m[self.space.y(760):, :self.space.x(480)] = 0
        m[self.space.y(900):] = 0
        m[self.space.y(640):, self.space.x(1640):] = 0
        n, lab, st, _ = cv2.connectedComponentsWithStats(m, 8)
        keep = np.zeros_like(m)
        for i in range(1, n):
            x, y, w, h, area = st[i]
            if (w * w + h * h) ** 0.5 > 40 * s and area < 0.3 * w * h:   # long and thin
                keep[lab == i] = 1
        pts = cv2.findNonZero(keep)
        if pts is None or len(pts) < 900 * s:
            return None
        return cv2.convexHull(pts).reshape(-1, 2)


class Known:
    """Buttons that were read once. They always look the same and never move, so the next time a look at those few pixels
    is enough. Any window on top darkens or covers them, and then the words are read as usual."""

    def __init__(self):
        self.size, self.looks = None, {}
        self.last = None                                 # what the screen before this one was

    def learn(self, name, sc, t):
        if self.size != (sc.w, sc.h):
            self.size, self.looks = (sc.w, sc.h), {}
        m = t.h // 2
        box = (max(0, t.x - m), max(0, t.y - m), t.x + t.w + m, t.y + t.h + m)
        if not self.sees(name, sc):
            self.looks[name] = [*self.looks.get(name, []), (box, sc.patch(box).copy())][-4:]

    def sees(self, name, sc):
        return self.size == (sc.w, sc.h) and any(float(cv2.absdiff(sc.patch(box), look).mean()) < 9
                                                 for box, look in self.looks.get(name, []))


# --- pictures taught by the user -------------------------------------------------------------

TEACHABLE = {
    "boat_home": "The boat in your home village (sails to the Builder Base)",
    "boat_builder": "The boat in your Builder Base (sails home)",
    "elixir_cart": "The Elixir Cart in your Builder Base",
    "clock_tower": "The Clock Tower in your Builder Base",
    "loot_cart": "The Loot Cart in your home village",
    "air_defense": "An enemy Air Defense, for Lightning (optional)",
    "big_defense": "An enemy defence to freeze, like an Inferno Tower (optional)",
}


KNOWN = os.path.join(os.path.dirname(os.path.abspath(__file__)), "known")      # pictures that come with the macro


KNOWN_ZOOM = {}                                          # picture: the zoom it was found at last


def find_known(name, screen, threshold=0.70):
    """Looks for a picture that comes with the macro, or None. Its see-through part (grass, water) does not count,
    so it is also found on other scenery, and at any zoom. Wrong places score up to 0.61 on real screenshots.
    Something that looks different at times has a second picture, such as a cart that is nearly empty."""
    path = os.path.join(KNOWN, name + ".png")
    if not os.path.isfile(path):
        return None
    tpl = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
    small = cv2.resize(screen.img, None, fx=540 / screen.h, fy=540 / screen.h, interpolation=cv2.INTER_AREA)
    zooms, last = list(np.geomspace(0.6, 1.5, 13)), KNOWN_ZOOM.get(name)
    if last in zooms:                                    # the zoom hardly ever changes, so that one goes first
        zooms.sort(key=lambda z: abs(z - last))
    best = (0.0, None)
    for i, zoom in enumerate(zooms):
        if last and i == 3 and best[0] >= threshold:
            break
        t = cv2.resize(tpl, None, fx=zoom / 2, fy=zoom / 2, interpolation=cv2.INTER_AREA)
        if t.shape[0] >= small.shape[0] or t.shape[1] >= small.shape[1]:
            continue
        mask = np.dstack([(t[..., 3] > 127).astype(np.float32)] * 3)
        score = cv2.matchTemplate(small, t[..., :3], cv2.TM_CCOEFF_NORMED, mask=mask)
        score[~np.isfinite(score) | (score > 1.01)] = 0  # an even area has no score
        _, top, _, (x, y) = cv2.minMaxLoc(score)
        if top > best[0]:
            my, mx = np.nonzero(mask[..., 0])
            KNOWN_ZOOM[name] = zoom if top >= threshold else last
            best = (top, (round((x + mx.mean()) * screen.h / 540), round((y + my.mean()) * screen.h / 540)))
    return best[1] if best[0] >= threshold else find_known(name + "_2", screen, threshold)


class Taught:
    """Small pictures cut out on the Teach page. They are resized to the current screen. They go before the ones
    that come with the macro."""

    def __init__(self, folder):
        self.folder = folder
        os.makedirs(folder, exist_ok=True)

    def path(self, name):
        if name not in TEACHABLE:
            raise ValueError("Unknown picture")
        return os.path.join(self.folder, name + ".png")

    def save(self, name, img, box):
        """box is in pixels of img. Pictures are stored as if the screen were 1080 high."""
        x0, y0, x1, y1 = (int(v) for v in box)
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(img.shape[1], x1), min(img.shape[0], y1)
        if x1 - x0 < 12 or y1 - y0 < 12:
            raise ValueError("Draw a bigger box")
        f = 1080 / img.shape[0]
        crop = cv2.resize(img[y0:y1, x0:x1], None, fx=f, fy=f)
        with open(self.path(name), "wb") as fh:            # cv2.imwrite fails on some Windows paths
            fh.write(cv2.imencode(".png", crop)[1].tobytes())

    def have(self):
        return [n for n in TEACHABLE if os.path.isfile(self.path(n))]

    def knows(self, name):
        """There is a picture to look for, taught or one that comes with the macro."""
        return any(os.path.isfile(p) for p in (self.path(name), os.path.join(KNOWN, name + ".png")))

    def find(self, name, screen, threshold=0.72):
        if not os.path.isfile(self.path(name)):
            return find_known(name, screen)
        tpl = cv2.imdecode(np.fromfile(self.path(name), np.uint8), cv2.IMREAD_COLOR)
        best = (0.0, None)
        for zoom in (0.8, 0.9, 1.0, 1.1, 1.25):
            f = zoom * screen.h / 1080
            t = cv2.resize(tpl, None, fx=f, fy=f)
            if t.shape[0] >= screen.h or t.shape[1] >= screen.w or min(t.shape[:2]) < 8:
                continue
            _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(screen.img, t, cv2.TM_CCOEFF_NORMED))
            if score > best[0]:
                best = (score, (x + t.shape[1] // 2, y + t.shape[0] // 2))
        return best[1] if best[0] >= threshold else find_known(name, screen)
