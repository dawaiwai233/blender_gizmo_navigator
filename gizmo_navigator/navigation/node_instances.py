# SPDX-License-Identifier: GPL-3.0-or-later
"""Instance output of mesh Geometry Nodes modifiers, separate from direct faces."""
from collections import Counter

from .placements import Instance, MeshTrees


def has_nodes(src):
    return src.type == 'MESH' and any(m.type == 'NODES' for m in src.modifiers)


def node_instance(item, ob):
    if not (item.is_instance and item.parent and item.parent.type == 'MESH'
            and item.show_self and ob.type == 'MESH' and ob.original.type == 'MESH'):
        return False
    parent = item.parent.original
    return (not parent.is_evaluated and not parent.library and not parent.is_instancer
            and parent.mode == 'OBJECT' and has_nodes(parent))


def mesh_instance(ob, matrix, graph, trees):
    src = ob.original
    if not src.is_evaluated and src.mode == 'OBJECT':
        evaluated = src.evaluated_get(graph)
        # A generated mesh can report its host as the original object.
        if evaluated.is_evaluated and evaluated.type == 'MESH' and evaluated.data == ob.data:
            return Instance(src, matrix)
    tree = trees.get(ob.data)
    # A null target keeps the bounds and uses a native ray inside them.
    return Instance(None, matrix, tree) if tree is not None else None


class Output:
    def __init__(self):
        self.keys = Counter()
        self.dependencies = set()
        self.boxes = []
        self.total = 0

    def append(self, item, ob, key, graph, rules, trees, bounds):
        self.keys[key] += 1
        src = ob.original
        if not src.is_evaluated:
            self.dependencies.update((key[0], src.data.session_uid))
        if not ob.data.polygons:
            return
        self.total += 1
        if rules:
            allowed = rules.allows(key[0], key[2])
            if allowed != rules.allows(key[0]):
                rules.by_owner.add(key[0])
            if not allowed:
                return
        matrix = item.matrix_world
        self.boxes.append((*bounds(ob, matrix), mesh_instance(ob, matrix, graph, trees)))


class OutputUpdate:
    """Stage new placements in one graph pass. Do not retain evaluated RNA."""
    def __init__(self, previous, dirty):
        self.previous = previous
        self.dirty = dirty
        self.fresh = {uid: Output() for uid in previous if uid in dirty}
        self.checked = {}
        self.trees = MeshTrees()

    def visit(self, item, ob, key, graph, rules, bounds):
        owner = key[2]
        if owner in self.dirty or owner not in self.previous:
            if owner not in self.fresh:
                self.fresh[owner] = Output()
            self.fresh[owner].append(item, ob, key, graph, rules, self.trees, bounds)
        else:
            if owner not in self.checked:
                self.checked[owner] = Counter()
            self.checked[owner][key] += 1

    def remove_owner(self, uid):
        if uid in self.previous:
            if uid in self.checked or (uid in self.fresh and self.fresh[uid].keys):
                raise ValueError("Missing Geometry Nodes host")
            self.fresh[uid] = Output()

    def commit(self, index):
        for uid, old in self.previous.items():
            if uid not in self.fresh and self.checked.get(uid) != old.keys:
                raise ValueError("Unexpected Geometry Nodes output change")
        for uid, output in self.fresh.items():
            old = self.previous.pop(uid, None)
            if old:
                for box in old.boxes:
                    index.grid.remove(box)
                    index.dynamic.invalidate(box)
                    index.transforms.pop(box[-1], None)
            for box in output.boxes:
                if not index.grid.add(box):
                    raise ValueError("Instance grid capacity exceeded")
                index.dynamic.invalidate(box)
            if output.keys:
                self.previous[uid] = output
            if index.counts is not None:
                kept, total = index.counts
                index.counts = (kept + len(output.boxes) - (len(old.boxes) if old else 0),
                                total + output.total - (old.total if old else 0))
