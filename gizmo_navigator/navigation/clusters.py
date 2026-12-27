# SPDX-License-Identifier: GPL-3.0-or-later
"""Local batches of small, static collision meshes. No scene objects are created."""
from collections import OrderedDict
from math import floor

from mathutils.bvhtree import BVHTree


_MIN_GROUP = 6
_MAX_OBJECTS = 48
_MAX_TRIANGLES = 2048
_MAX_VERTICES = 4096
# Conservative accounting for both triangle data and tree nodes. Blender
# does not expose the exact allocation size of a BVHTree.
_BUDGET = 32 * 1024 * 1024
_MAX_TREES = 128


class Group:
    __slots__ = ('items', 'cost')

    def __init__(self, items, verts, triangles):
        # Retain original bounds and counts for splitting one local group
        # when a previously stationary member starts moving.
        self.items = items
        self.cost = 1024 + verts * 32 + triangles * 256

    def build(self, graph):
        vertices, triangles = [], []
        for box, _, _ in self.items:
            ob = box[-1].evaluated_get(graph)
            data = ob.data
            world = ob.matrix_world
            offset = len(vertices)
            if (offset + len(data.vertices) > _MAX_VERTICES or
                    len(triangles) + len(data.loop_triangles) > _MAX_TRIANGLES or
                    not world.to_3x3().determinant()):
                return None
            vertices.extend(world @ v.co for v in data.vertices)
            for tri in data.loop_triangles:
                a, b, c = tri.vertices
                triangles.append((offset + a, offset + b, offset + c))
        return BVHTree.FromPolygons(vertices, triangles, all_triangles=True) if triangles else None


def bucket(box):
    # A bounded 3D neighborhood. A wide floor must not drag unrelated
    # rooms into the same group or share their vertical bounds.
    l, r, b, t, low, high, _ = box
    return (floor((l+r+4)/8), floor((b+t+4)/8), floor((low+high+4)/8))


def _dense(items):
    # Require a dense 1 m core before packing the surrounding 4 m bucket.
    # This keeps neighboring slats together across fine grid boundaries but
    # leaves sparse stair treads in their original coordinate systems.
    counts = {}
    for box, _, _ in items:
        left, right, bottom, top = box[:4]
        key = floor((left+right+1)/2), floor((bottom+top+1)/2)
        counts[key] = counts.get(key, 0) + 1
        if counts[key] >= _MIN_GROUP:
            return True
    return False


def _pack(items, verts, triangles):
    if len(items) < _MIN_GROUP:
        for box, _, _ in items:
            yield box
        return
    l, r, b, t, low, high, _ = zip(*(item[0] for item in items))
    yield (min(l), max(r), min(b), max(t), min(low), max(high),
           Group(items, verts, triangles))


def pack(items):
    """Each original belongs to just one group, shared by all cells it spans."""
    if len(items) < _MIN_GROUP or not _dense(items):
        for box, _, _ in items:
            yield box
        return
    batch = []
    verts = triangles = 0
    for item in items:
        _, nv, nt = item
        if (len(batch) >= _MAX_OBJECTS or verts + nv > _MAX_VERTICES or
                triangles + nt > _MAX_TRIANGLES):
            yield from _pack(batch, verts, triangles)
            batch = []
            verts = triangles = 0
        batch.append(item)
        verts += nv
        triangles += nt
    yield from _pack(batch, verts, triangles)


class TreeCache:
    def __init__(self):
        self.trees = OrderedDict()
        self.used = 0

    def discard(self, group):
        if group in self.trees:
            del self.trees[group]
            self.used -= group.cost

    def get(self, group, graph):
        if group in self.trees:
            self.trees.move_to_end(group)
            return self.trees[group]
        while self.trees and (self.used + group.cost > _BUDGET or len(self.trees) >= _MAX_TREES):
            oldest, _ = self.trees.popitem(last=False)
            self.used -= oldest.cost
        tree = group.build(graph)
        self.trees[group] = tree
        self.used += group.cost
        return tree
