# SPDX-License-Identifier: GPL-3.0-or-later
"""Moving meshes use independent XY cells. Static height blocks stay intact."""
from heapq import merge
from math import floor, isfinite
from operator import itemgetter

from .columns import Column, Grid, PAD, _MAX_ENTRIES, invalidate


class _LayeredColumn(Column):
    """Keep deep shafts lazy and preserve top-to-bottom early termination."""
    __slots__ = ('fixed', 'moving')

    def __init__(self, fixed, moving):
        self.fixed = fixed
        self.moving = moving
        self.blocks = True

    def candidates(self, low, high):
        return merge(self.fixed.candidates(low, high), self.moving.candidates(low, high),
                     key=itemgetter(5), reverse=True)


def local_bounds(ob):
    corners = ob.bound_box
    if corners is None:
        raise ValueError("Missing local bounds")
    xs, ys, zs = zip(*corners)
    l, r, b, t, lo, hi = min(xs), max(xs), min(ys), max(ys), min(zs), max(zs)
    if l == r == b == t == lo == hi == -1:
        raise ValueError("Invalid local bounds")
    return ((l+r)*0.5, (b+t)*0.5, (lo+hi)*0.5,
            (r-l)*0.5, (t-b)*0.5, (hi-lo)*0.5)


def world_box(src, matrix, local):
    # Absolute linear transform of the half extents bounds all eight corners,
    # including shear from parenting, nonuniform scale and reflections.
    u, v, w, x, y, z = local
    i, j, k, offset = matrix[0]
    a = i*u + j*v + k*w + offset
    dx = abs(i)*x + abs(j)*y + abs(k)*z
    i, j, k, offset = matrix[1]
    b = i*u + j*v + k*w + offset
    dy = abs(i)*x + abs(j)*y + abs(k)*z
    i, j, k, offset = matrix[2]
    c = i*u + j*v + k*w + offset
    dz = abs(i)*x + abs(j)*y + abs(k)*z
    if not isfinite(a+b+c+dx+dy+dz):
        raise ValueError("Invalid moving collision bounds")
    eps = max(1e-5, max(abs(a)+dx, abs(b)+dy, abs(c)+dz) * 1e-6)
    return (a-dx-eps, a+dx+eps, b-dy-eps, b+dy+eps, c-dz-eps, c+dz+eps, src)


class DynamicGrid:
    def __init__(self):
        self.local = {}
        self.boxes = {}
        self.footprints = {}
        self.levels = {}
        self.entries = 0
        self.recent = {}

    def invalidate(self, box):
        # Mixed columns store the boxes themselves, including any static
        # groups. Invalidate the old AND new extents even within one cell.
        invalidate(self.recent, box)

    def _unlink(self, src):
        scale, x0, x1, y0, y1, count = self.footprints.pop(src)
        cells = self.levels[scale]
        for i in range(x0, x1+1):
            for j in range(y0, y1+1):
                cell = cells[i, j]
                cell.remove(src)
                if not cell:
                    del cells[i, j]
        if not cells:
            del self.levels[scale]
        self.entries -= count

    def remove(self, src):
        self._unlink(src)
        del self.boxes[src]
        self.local.pop(src, None)

    def put(self, box):
        src = box[-1].session_uid
        self.boxes[src] = box
        # Session UIDs remain usable even after Blender frees an object.
        footprint = Grid._footprint(box, 4)
        old = self.footprints.get(src)
        if old == footprint:
            return
        if old:
            self._unlink(src)
        self.footprints[src] = footprint
        scale, x0, x1, y0, y1, count = footprint
        self.entries += count
        if self.entries > _MAX_ENTRIES:
            raise ValueError("Moving grid capacity exceeded")
        cells = self.levels.setdefault(scale, {})
        for i in range(x0, x1+1):
            for j in range(y0, y1+1):
                cells.setdefault((i, j), set()).add(src)

    def column(self, static, x, y):
        key = i, j = floor(x), floor(y)
        cached = self.recent.get(key)
        if cached is not None:
            return cached
        fixed = static.column(x, y)
        local = []
        for scale, cells in self.levels.items():
            for src in cells.get((i//scale, j//scale), ()):
                b = self.boxes[src]
                if b[0] <= i+1+PAD and b[1] >= i-PAD and b[2] <= j+1+PAD and b[3] >= j-PAD:
                    local.append(b)
        if not local:
            column = fixed
        elif fixed.blocks:
            column = _LayeredColumn(fixed, Column(local))
        else:
            column = Column(fixed.boxes + local)
        if len(self.recent) >= 64:
            self.recent.clear()
        self.recent[key] = column
        return column
