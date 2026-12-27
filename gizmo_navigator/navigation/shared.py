# SPDX-License-Identifier: GPL-3.0-or-later
"""Track mesh users independently of object-specific modifiers."""
from array import array
from .node_instances import has_nodes


def _surface(data, budget):
    # Exact comparisons, including tessellation and winding. Never use
    # vertex counts or bounds alone to infer that a surface is unchanged.
    if 12 * len(data.vertices) > budget or 4 * len(data.loops) > budget:
        return None
    triangles = data.loop_triangles
    if 12 * (len(data.vertices) + len(triangles)) > budget:
        return None
    xyz = array('f', [0]) * (3 * len(data.vertices))
    ids = array('i', [0]) * (3 * len(triangles))
    if xyz:
        data.vertices.foreach_get("co", xyz)
    if ids:
        triangles.foreach_get("vertices", ids)
    return xyz.tobytes() + ids.tobytes(), len(xyz)


class MeshUsers:
    """Original IDs only. Limit shared surface comparisons to 8 MiB per index."""
    def __init__(self):
        self.users = {}
        self.owner = {}
        self.plain = set()
        self.nodes = {}
        self.saved = {}
        self.free = 8 * 1024 * 1024

    def forget(self, uid):
        key = self.owner.pop(uid, None)
        if key is None:
            return
        self.plain.discard(uid)
        self.nodes.pop(uid, None)
        users = self.users[key]
        del users[uid]
        if not users:
            del self.users[key]
            old = self.saved.pop(key, None)
            if old:
                self.free += len(old[0])

    def bind(self, uid, src):
        data = src.data
        key = data.session_uid
        if key != self.owner.get(uid):
            self.forget(uid)
            self.owner[uid] = key
            self.users.setdefault(key, {})[uid] = src
        if has_nodes(src):
            self.nodes[uid] = src
        else:
            self.nodes.pop(uid, None)
        if src.modifiers or data.shape_keys or src.mode != 'OBJECT':
            self.plain.discard(uid)
        else:
            self.plain.add(uid)
            if data.users > 1 and key not in self.saved:
                surface = self.saved[key] = _surface(data, self.free)
                if surface:
                    self.free -= len(surface[0])

    def expand(self, changes):
        # A modifier on one object can tag every other user as geometry.
        # Verify the base surface once. Modified users must always be
        # re-evaluated, including after the very last modifier was removed.
        shared = False
        for key in tuple(changes.data):
            users = self.users.get(key)
            if not users or (len(users) == 1 and key not in self.saved):
                continue
            shared = True
            data = None
            for uid, src in users.items():
                if uid in changes.objects and changes.objects[uid][0] is None:
                    continue
                if src.data.session_uid == key:
                    data = src.data
                    break
            if data is None:
                continue
            old = self.saved.get(key)
            same = False
            if old and not data.is_editmode:
                self.free += len(old[0])
                new = self.saved[key] = _surface(data, self.free)
                if new:
                    self.free -= len(new[0])
                    same = new == old
            for uid, src in users.items():
                if uid in changes.objects and changes.objects[uid][0] is None:
                    continue
                if src.data.session_uid != key:
                    continue
                if (same and uid in self.plain and uid not in changes.transforms
                        and not src.modifiers and not data.shape_keys and src.mode == 'OBJECT'):
                    changes.objects.pop(uid, None)
                else:
                    changes.objects[uid] = src, True
            changes.data.discard(key)
        return shared
