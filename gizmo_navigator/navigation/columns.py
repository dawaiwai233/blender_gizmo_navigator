# SPDX-License-Identifier: GPL-3.0-or-later
"""Sparse XY grids of different resolutions with lazy vertical indexing."""
from collections import OrderedDict
from math import floor
from operator import itemgetter
from .clusters import Group


PAD = 0.5
_BLOCK = 12
_MAX_CELLS = 36
_MAX_ENTRIES = 300_000


def invalidate(recent, box):
    """Forget cached columns that overlap a changed static or moving box."""
    if recent and box is not None:
        left, right, bottom, top = box[:4]
        for i, j in tuple(recent):
            if (left <= i+1+PAD and right >= i-PAD and
                    bottom <= j+1+PAD and top >= j-PAD):
                del recent[i, j]


class Column:
    """Highest bounds first. A long downward ray can stop at a proven hit."""
    __slots__ = ('boxes', 'blocks')

    def __init__(self, boxes):
        boxes.sort(key=itemgetter(5), reverse=True)
        self.boxes = boxes
        self.blocks = []
        if len(boxes) > _BLOCK:
            for i in range(0, len(boxes), _BLOCK):
                part = boxes[i:i + _BLOCK]
                self.blocks.append((min(b[4] for b in part), part[0][5], part))

    def overlap(self, low, high):
        # The minimum is per block. A shaft can span many floors.
        for bottom, top, boxes in self.blocks:
            if top < low:
                break
            if bottom <= high:
                yield from boxes

    def candidates(self, low, high):
        return self.overlap(low, high) if self.blocks else self.boxes


class Grid:
    def __init__(self):
        self.levels = {}
        self.recent = OrderedDict()
        self.entries = 0
        self.groups = 0

    @staticmethod
    def _footprint(box, scale=1):
        # Each box goes into exactly one level. Padding covers the complete
        # probe from any point within a one-unit cell, even at negative XY.
        left, right, bottom, top = box[:4]
        while True:
            x0, x1 = floor((left-PAD)/scale), floor((right+PAD)/scale)
            y0, y1 = floor((bottom-PAD)/scale), floor((top+PAD)/scale)
            size = (x1-x0+1) * (y1-y0+1)
            if size <= _MAX_CELLS:
                break
            scale *= 4
        return scale, x0, x1, y0, y1, size

    def add(self, box):
        if self.recent:
            invalidate(self.recent, box)
        scale, x0, x1, y0, y1, size = self._footprint(box)
        self.entries += size
        if self.entries > _MAX_ENTRIES:
            return False
        if isinstance(box[-1], Group):
            self.groups += 1
        cells = self.levels.setdefault(scale, {})
        for i in range(x0, x1+1):
            for j in range(y0, y1+1):
                cells.setdefault((i, j), []).append(box)
        return True

    def remove(self, old):
        scale, x0, x1, y0, y1, size = self._footprint(old)
        if scale != 1 and self.recent:
            invalidate(self.recent, old)
        cells = self.levels[scale]
        for i in range(x0, x1+1):
            for j in range(y0, y1+1):
                if scale == 1:
                    self.recent.pop((i, j), None)
                cell = cells[i, j]
                # Multiple deleted Blender objects can compare equal. Match
                # the exact box without touching an invalid RNA reference.
                for n, box in enumerate(cell):
                    if box is old:
                        del cell[n]
                        break
                else:
                    raise ValueError("Missing static collision box")
                if not cell:
                    del cells[i, j]
        if not cells:
            del self.levels[scale]
        self.entries -= size
        if isinstance(old[-1], Group):
            self.groups -= 1

    def column(self, x, y):
        key = i, j = floor(x), floor(y)
        if key in self.recent:
            self.recent.move_to_end(key)
            return self.recent[key]
        boxes = []
        for scale, cells in self.levels.items():
            local = cells.get((i//scale, j//scale), ())
            if scale == 1:
                boxes.extend(local)
            else:
                boxes.extend(b for b in local if b[0] <= i+1+PAD and b[1] >= i-PAD
                             and b[2] <= j+1+PAD and b[3] >= j-PAD)
        if len(self.recent) >= 64:
            self.recent.popitem(last=False)
        self.recent[key] = column = Column(boxes)
        return column
