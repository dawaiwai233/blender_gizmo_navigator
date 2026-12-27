# SPDX-License-Identifier: GPL-3.0-or-later
"""Coalesce graph notifications until the next Walk query."""
from collections import Counter
from math import isfinite

from mathutils import Vector

from .clusters import Group, bucket, pack
from .columns import _MAX_ENTRIES
from .dynamic import local_bounds, world_box
from .node_instances import OutputUpdate, has_nodes, node_instance
from .placements import Instance, auxiliary, proxies, visibility, visibility_snapshot
from .shared import MeshUsers


def _local_mesh(src):
    # Mesh Geometry Nodes output is verified separately in _members.
    return (src.type == 'MESH' and not src.data.library
            and not any(mod.type == 'PARTICLE_SYSTEM' for mod in src.modifiers))


def bounds(ob, matrix):
    corners = ob.bound_box
    if corners is None or all(tuple(v) == (-1, -1, -1) for v in corners):
        raise ValueError("No reliable collision bounds")
    xs, ys, zs = zip(*(matrix @ Vector(v) for v in corners))
    coords = xs + ys + zs
    if not all(map(isfinite, coords)):
        raise ValueError("Non-finite collision bounds")
    eps = max(1e-5, max(map(abs, coords)) * 1e-6)
    return (min(xs)-eps, max(xs)+eps, min(ys)-eps, max(ys)+eps,
            min(zs)-eps, max(zs)+eps)


def placement(item, ob):
    # Scene updates can be a loop restart, visibility changes or relinking.
    # Verify the evaluated membership without keeping any evaluated IDs.
    if auxiliary(ob):
        return None
    key = (ob.original.session_uid, item.show_self)
    if item.is_instance:
        owner = item.parent.original.session_uid if item.parent else None
        return (*key, owner, tuple(map(tuple, item.matrix_world)))
    return key


class Changes:
    """Promote direct meshes once, retaining static groups outside the edit."""
    def __init__(self, boxes, dependent, placements, rules=None, refreshable=None):
        self.rules = rules
        self.placements = Counter(placements)
        self.eye_hidden = {}
        self.check_scene = False
        self.scene_only = True
        self.snapshot = None
        self.check_kind = "Scene"
        self.modifier_update = False
        self.membership = ""
        self.filtered = ''
        self.reason = ''
        self.emitters = {ob.session_uid for ob in dependent if ob.type in {'EMPTY', 'CAMERA', 'LIGHT'}}
        self.dependent = {ob.session_uid for ob in dependent}
        self.placed = {}
        self.sources = {}
        self.instance_data = {}
        self.converted_data = {}
        self.refresh = set()
        self.notified = False
        if refreshable:
            self.track_placements(refreshable)
        # Blender invalidates the hash of RNA wrappers when objects are
        # deleted. Persistent lookup keys must survive that invalidation.
        self.direct = {}
        self.grouped = {}
        for box in boxes:
            ob = box[-1]
            if isinstance(ob, Group):
                for member, _, _ in ob.items:
                    src = member[-1]
                    if src not in dependent or src.session_uid in self.sources:
                        self.direct[src.session_uid] = member
                        self.grouped[src.session_uid] = box
            elif (getattr(ob, 'type', None) == 'MESH'
                  and (ob not in dependent or ob.session_uid in self.sources)):
                self.direct[ob.session_uid] = box
        self.limit = min(4096, max(1024, len(self.direct) // 2))
        self.objects = {}
        self.transforms = set()
        self.meshes = MeshUsers()
        self.shared = False
        self.data = set()
        self.ignored = set()
        self.outputs = {}
        self.node_dirty = set()
        self.node_tree = False

    def track_placements(self, groups):
        # Only accept owners whose entire set of evaluated placements is
        # understood. Mixed procedural output still needs the native path.
        counts = Counter()
        occurrences = Counter()
        for key, n in self.placements.items():
            occurrences[key[0]] += n
            if len(key) == 4:
                counts[key[2]] += n
        owners = {}
        seen = Counter()
        for uid, records in groups.items():
            if not uid or counts[uid] != len(records):
                continue
            if records[0][0][0] == uid:
                if (len(records) != 1 or occurrences[uid] != 2
                        or isinstance(records[0][1][-1], Instance)):
                    continue
                src = records[0][1][-1]
                self.converted_data.setdefault(src.data.session_uid, set()).add(uid)
            else:
                if occurrences[uid] != 1:
                    continue
                for key, box in records:
                    owners.setdefault(key[0], set()).add(uid)
                    seen[key[0]] += 1
                    data_uid = box[-1].source.data.session_uid
                    self.instance_data.setdefault(data_uid, set()).add(uid)
            self.placed[uid] = records
        for uid, ids in owners.items():
            direct = self.placements[uid, True]
            if (seen[uid] + direct == occurrences[uid] and uid not in counts
                    and (not direct or not self.rules)):
                self.sources[uid] = ids

    def clear(self):
        self.objects.clear()
        self.node_dirty.clear()
        self.node_tree = False
        self.refresh.clear()
        self.transforms.clear()
        self.data.clear()
        self.check_scene = False
        self.scene_only = True
        self.filtered = ''

    def reject(self, reason):
        self.reason = reason
        return False

    def collect(self, graph):
        # Never store evaluated objects, update records or instance iterators.
        # A single edit can be reported by both callbacks before the next ray.
        self.reason = ""
        self.notified = False
        for update in graph.updates:
            self.notified = True
            src = update.id.original
            if src is None or src.is_evaluated:
                return self.reject("Unknown ID")
            kind = src.id_type
            # Accumulate across callbacks. A later selection or cursor event
            # must never mask a structural edit in the same pending batch.
            if self.scene_only and (kind != 'SCENE' or src != graph.scene.original
                                    or update.is_updated_geometry or update.is_updated_transform
                                    or update.is_updated_shading):
                self.scene_only = False
            if kind == 'COLLECTION' and self.rules and src.session_uid in self.rules.collections:
                if not update.is_updated_geometry:
                    self.rules.dirty = True
                continue
            if self.ignored and src.session_uid in self.ignored:
                # A linked list can exclude a direct surface while allowing
                # an instance emitted by it (or vice versa).
                if self.outputs:
                    for owner, output in self.outputs.items():
                        if src.session_uid == owner or src.session_uid in output.dependencies:
                            self.node_dirty.add(owner)
                            self.check_scene = True
                if kind == 'OBJECT' and has_nodes(src):
                    self.node_dirty.add(src.session_uid)
                    self.check_scene = True
                continue
            # Filter individual records only. A driver can still tag a mesh,
            # its transform or a geometry node tree in the same update batch.
            if kind in {'ACTION', 'CAMERA', 'LIGHT'}:
                continue
            if kind == 'NODETREE' and src.bl_idname == 'GeometryNodeTree':
                self.node_tree = self.check_scene = True
                continue
            if kind in {'MATERIAL', 'WORLD'} or (kind == 'NODETREE' and src.bl_idname == 'ShaderNodeTree'):
                self.filtered = "Shading"
                continue
            if kind in {'COLLECTION', 'SCENE'}:
                # Membership and visibility still need to be verified even
                # when the only new members are cameras, lights or empties.
                self.check_scene = True
                continue
            geometry = update.is_updated_geometry
            transform = update.is_updated_transform
            if kind in {'CURVE', 'META'} and src.session_uid in self.converted_data:
                self.refresh.update(self.converted_data[src.session_uid])
                self.check_scene = True
                continue
            if kind == 'MESH' and update.is_updated_shading and not (geometry or transform):
                self.filtered = "Shading"
                continue
            if kind in {'MESH', 'KEY'}:
                if src.session_uid in self.instance_data:
                    self.refresh.update(self.instance_data[src.session_uid])
                    self.check_scene = True
                self.data.add(src.session_uid)
                if len(self.data) > 2 * self.limit:
                    return self.reject("Large batch")
                continue
            if kind != 'OBJECT':
                return self.reject("Node tree" if kind == 'NODETREE' else "Dependencies")
            if not (geometry or transform):
                # Linking an unrelated helper can tag every instancer for
                # shading. Check its placements instead of dropping the grid.
                if src.is_instancer or (self.emitters and src.session_uid in self.emitters):
                    self.check_scene = True
                self.filtered = self.filtered or "Display"
                continue
            uid = src.session_uid
            if uid in self.outputs or uid in self.meshes.nodes or (geometry and has_nodes(src)):
                self.node_dirty.add(uid)
                self.check_scene = True
            if uid in self.placed or uid in self.sources:
                self.check_scene = True
                if uid in self.placed:
                    self.refresh.add(uid)
                    continue
                self.refresh.update(self.sources[uid])
                if uid not in self.direct:
                    if self.placements[uid, True]:
                        return self.reject("Instances")
                    continue
            if auxiliary(src):
                if src.session_uid in self.emitters:
                    return self.reject("Instances")
                self.filtered = self.filtered or "Non-collider"
                continue
            if src.is_instancer or (uid in self.dependent and uid not in self.sources):
                return self.reject("Instances")
            if uid not in self.direct:
                if src.type != 'MESH' or not uid:
                    return self.reject("Object change")
                # New placements are only accepted after verifying the
                # complete evaluated membership at the next Walk query.
                self.check_scene = True
            # Refresh the debounce on every evaluation of an unsupported
            # animated mesh, including while native queries are in use.
            if geometry and uid in self.direct and not _local_mesh(src):
                return self.reject("Geometry")
            if transform:
                self.transforms.add(uid)
            self.objects[uid] = src, geometry or (uid in self.objects and self.objects[uid][1])
            if len(self.transforms) > self.limit or len(self.objects) > 65536:
                return self.reject("Large batch")
        return True

    def _split(self, index, box, detached, repack):
        group = box[-1]
        index.cache.discard(group)
        index.grid.remove(box)
        remaining = [item for item in group.items if id(item[0]) not in detached]
        remaining.extend(repack.get(group, ()))
        for member, _, _ in remaining:
            self.grouped.pop(member[-1].session_uid, None)
        for part in pack(remaining):
            if group in repack:
                index.dynamic.invalidate(part)
            if not index.grid.add(part):
                raise ValueError("Static grid capacity exceeded")
            if isinstance(part[-1], Group):
                for member, _, _ in part[-1].items:
                    uid = member[-1].session_uid
                    if uid in self.direct:
                        self.grouped[uid] = part

    def _eye_change(self, snapshot):
        # Only a scene-only notification within the same frame and layer
        # tree qualifies. Restore only meshes previously hidden by this path.
        if not snapshot or snapshot[:2] != self.snapshot[:2] or self.rules:
            return False
        before, after = set(self.snapshot[2]), set(snapshot[2])
        gone, added = before - after, after - before
        if (not gone and not added) or len(gone) + len(added) > self.limit:
            return False
        for uid in gone:
            if (uid in self.outputs or uid in self.sources or self.direct.get(uid) is None
                    or self.placements[uid, True] != 1):
                return False
        for uid in added:
            src = self.eye_hidden.get(uid)
            if (src is None or src.session_uid != uid or src.is_instancer
                    or src.type != 'MESH' or src.modifiers):
                return False
        for uid in gone:
            self.eye_hidden[uid] = self.direct[uid][-1]
            del self.placements[uid, True]
            self.objects[uid] = None, False
        for uid in added:
            self.objects[uid] = self.eye_hidden.pop(uid), True
            self.placements[uid, True] = 1
        self.membership = "Visibility"
        return True

    def _members(self, index, graph):
        """Stage direct membership edits without touching any removed object."""
        self.eye_hidden.clear()
        layer, hidden = visibility(graph)
        if self.rules and self.rules.proxies != proxies(graph, layer, self.rules):
            return self.reject("Hidden proxies")
        current = []
        candidates = {}
        outputs = OutputUpdate(self.outputs, self.node_dirty)
        replacements = {}
        if self.refresh:
            for owner in self.refresh:
                for key, box in self.placed[owner]:
                    replacements.setdefault(key[:3], []).append(box)
        refreshed = {}
        for item in graph.object_instances:
            ob = item.object
            if hidden:
                root = item.parent if item.is_instance and item.parent else ob
                if root.original.session_uid in hidden:
                    continue
            key = placement(item, ob)
            if key is None:
                continue
            if node_instance(item, ob):
                outputs.visit(item, ob, key, graph, self.rules, bounds)
                continue
            current.append(key)
            uid = key[0]
            if (not item.is_instance and uid in self.refresh
                    and ob.type == 'MESH' and ob.data.polygons):
                return self.reject("Instances")
            if self.refresh and len(key) == 4 and key[2] in self.refresh:
                pending = replacements.get(key[:3])
                if (not pending or ob.type != 'MESH' or not item.show_self
                        or not ob.data.polygons or ob.original.is_evaluated):
                    return self.reject("Instances")
                previous = pending.pop()[-1]
                if uid == key[2]:
                    if (item.parent.mode != 'OBJECT' or item.parent.modifiers
                            or item.parent.is_instancer or item.matrix_world != item.parent.matrix_world
                            or ob.original != previous
                            or uid not in self.converted_data.get(ob.original.data.session_uid, ())):
                        return self.reject("Conversion")
                    target = previous
                else:
                    src = ob.original
                    evaluated = src.evaluated_get(graph)
                    if (src != previous.source or key[2] not in self.instance_data.get(src.data.session_uid, ())
                            or src.mode != 'OBJECT' or not evaluated.is_evaluated or evaluated.data != ob.data):
                        return self.reject("Instances")
                    target = Instance(src, item.matrix_world)
                    if uid in self.sources and src.data.session_uid not in self.meshes.users:
                        self.data.discard(src.data.session_uid)
                box = (*bounds(ob, item.matrix_world), target)
                refreshed.setdefault(key[2], []).append((key, box))
            if (uid not in self.direct and not item.is_instance and item.show_self
                    and ob.type == 'MESH' and not ob.original.is_evaluated):
                candidates[uid] = ob.original
        old, new = self.placements, Counter(current)
        if self.refresh:
            if any(replacements.values()):
                return self.reject("Instances")
            # Account for moved matrices without masking any other change.
            old = old.copy()
            for owner, records in refreshed.items():
                old.subtract(key for key, box in self.placed[owner])
                old.update(key for key, box in records)
            old += Counter()
        added = {}
        if old != new:
            # Order may change even when membership is identical. Compare
            # multiplicities, including the owner and matrix of each instance.
            gone, added = old - new, new - old
            if len(gone) + len(added) > self.limit:
                return self.reject("Large batch")
            for delta in (gone, added):
                for key, n in delta.items():
                    if (len(key) != 2 or not key[1] or not key[0] or n != 1
                            or key[0] in self.dependent or (key in old and key in new)):
                        return self.reject("Scene members")
            for uid, _ in gone:
                if uid not in self.direct or (self.rules and uid in self.rules.proxies):
                    return self.reject("Scene members")
                outputs.remove_owner(uid)
                self.objects[uid] = None, False
            for uid, _ in added:
                if (uid not in candidates or uid in self.direct
                        or (self.rules and not self.rules.allows(uid))):
                    return self.reject("Scene members")
                self.objects[uid] = candidates[uid], True
            if gone or added:
                if self.scene_only or hidden != index.hidden:
                    self.membership = "Visibility"
                elif gone and added:
                    self.membership = "Scene members"
                else:
                    self.membership = "Added" if added else "Removed"
        self.placements = new
        # An unindexed object with unchanged membership may already exist as
        # a fallback box, an instance source, or an excluded placement.
        if any(uid not in self.direct and (uid, True) not in added for uid in self.objects):
            return self.reject("Object change")
        if outputs.fresh or self.outputs:
            outputs.commit(index)
            if index.grid.entries + index.dynamic.entries > _MAX_ENTRIES:
                return self.reject("Grid capacity")
        if self.node_dirty or outputs.fresh:
            self.membership = self.membership or "Geometry Nodes"
        if refreshed:
            for owner, records in refreshed.items():
                for key, box in self.placed[owner]:
                    index.grid.remove(box)
                    index.dynamic.invalidate(box)
                    index.transforms.pop(owner if key[0] == owner else box[-1], None)
                for key, box in records:
                    index.dynamic.invalidate(box)
                    if not index.grid.add(box):
                        return self.reject("Grid capacity")
                self.placed[owner] = records
            if index.grid.entries + index.dynamic.entries > _MAX_ENTRIES:
                return self.reject("Grid capacity")
            self.membership = "Instances" if any(k[0] != k[2] for k in replacements) else "Converted"
        index.hidden = hidden
        return True

    def apply(self, index, graph):
        self.reason = "Geometry"
        self.modifier_update = False
        self.membership = ""
        self.shared = False
        self.check_kind = "Scene"
        # A tree change normally tags its object users too. If the tree is
        # the only notification, validate all known mesh hosts conservatively.
        if self.node_tree and not self.node_dirty:
            self.node_dirty.update(self.meshes.nodes)
            self.node_dirty.update(self.outputs)
        if self.data:
            for uid in self.meshes.nodes:
                if self.meshes.owner[uid] in self.data:
                    self.node_dirty.add(uid)
        for uid, output in self.outputs.items():
            if not output.dependencies.isdisjoint(self.data) or not output.dependencies.isdisjoint(self.objects):
                self.node_dirty.add(uid)
        if self.node_dirty:
            self.check_scene = True
            for uid in self.node_dirty:
                src = self.meshes.nodes.get(uid)
                if src is not None:
                    self.objects[uid] = src, True
        if self.check_scene:
            snapshot = visibility_snapshot(graph)
            if (self.scene_only and not self.objects and not self.data and self.snapshot is not None
                    and not (self.rules and self.rules.dirty)):
                if snapshot == self.snapshot:
                    self.check_kind = "Visibility"
                    self.clear()
                    return True
                self._eye_change(snapshot)
            if not self.membership and not self._members(index, graph):
                return False
            self.snapshot = snapshot
            self.check_scene = False
        self.shared = self.meshes.expand(self) if self.data else False
        if len(self.objects) > self.limit and not (self.shared and len(self.objects) <= 65536):
            return self.reject("Large batch")
        # Validate the whole batch before touching the grid. Unmatched mesh
        # or shape-key notifications could also affect a group or instance.
        if not self.objects:
            if self.data:
                return False
            if self.shared:
                self.check_kind = "Shared mesh"
            self.clear()
            return True
        dynamic = index.dynamic
        changed = []
        split = {}
        repack = {}
        static = set()
        count_delta = 0
        for uid, (src, geometry) in self.objects.items():
            old = self.direct.get(uid)
            if uid in self.grouped:
                group_box = self.grouped[uid]
                split[group_box[-1]] = group_box
            if src is None:
                count_delta -= int(old is not None)
                changed.append((uid, old, None, None))
                continue
            ob = src.evaluated_get(graph)
            if (not ob.is_evaluated or ob.type != 'MESH' or ob.mode != 'OBJECT'
                    or ob.is_instancer or src.library
                    or (ob.hide_viewport and not (self.rules and src.session_uid in self.rules.proxies))):
                return False
            if geometry:
                if (uid in self.direct or src.data.session_uid in self.data) and not _local_mesh(src):
                    return False
                if src.modifiers:
                    self.modifier_update = True
                self.data.discard(src.data.session_uid)
                if src.data.shape_keys:
                    self.data.discard(src.data.shape_keys.session_uid)
            # Stage the whole batch from the latest evaluation. No evaluated
            # object or mesh survives this call. Blender builds the local ray
            # tree lazily when a ray actually reaches the new bounds.
            local = None if geometry else dynamic.local.get(uid)
            if local is None and ob.data.polygons:
                local = local_bounds(ob)
            new = world_box(src, ob.matrix_world, local) if local is not None else None
            # A shared data edit shouldn't turn a dense static grating into
            # hundreds of independent ray tests. Repack just its old groups.
            if (self.shared and geometry and uid in self.grouped and uid not in self.transforms
                    and new and not src.modifiers and not src.data.shape_keys
                    and bucket(old) == bucket(new)
                    and max(new[1]-new[0], new[3]-new[2], new[5]-new[4]) < 8):
                nv = len(ob.data.vertices)
                nt = len(ob.data.loops) - 2 * len(ob.data.polygons)
                if 0 < nt <= 256 and nv <= 512:
                    repack.setdefault(group_box[-1], []).append((new, nv, nt))
                    static.add(uid)
            if (old is None) != (new is None):
                if self.rules and src.session_uid in self.rules.proxies:
                    return self.reject("Hidden proxies")
                count_delta += 1 if new is not None else -1
            changed.append((uid, old, new, local))
        if self.data:
            return False

        # Avoid scanning the bounded mixed-column cache for every member
        # of a large batch. Static columns and unrelated BVHs stay intact.
        if len(changed) > 8:
            dynamic.recent.clear()
        for group_box in split.values():
            dynamic.invalidate(group_box)
        detached = set()
        for uid, old, new, local in changed:
            # Even a rotation leaving the bounds unchanged can move a face.
            index.transforms.pop(uid, None)
            if self.grouped.pop(uid, None) is not None:
                detached.add(id(old))
            else:
                dynamic.invalidate(old)
                if old is not None and uid not in dynamic.boxes:
                    index.grid.remove(old)
            if new is None:
                if uid in dynamic.boxes:
                    dynamic.remove(uid)
            elif uid not in static:
                dynamic.invalidate(new)
                dynamic.local[uid] = local
                dynamic.put(new)
            if self.objects[uid][0] is None:
                self.meshes.forget(uid)
                del self.direct[uid]
            else:
                self.direct[uid] = new
                src, geometry = self.objects[uid]
                if geometry:
                    self.meshes.bind(uid, src)
        for box in split.values():
            self._split(index, box, detached, repack)
        if index.grid.entries + dynamic.entries > _MAX_ENTRIES:
            return self.reject("Grid capacity")
        if count_delta and index.counts is not None:
            kept, total = index.counts
            index.counts = kept + count_delta, total + count_delta
        self.clear()
        return True
