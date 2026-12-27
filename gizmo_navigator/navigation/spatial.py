# SPDX-License-Identifier: GPL-3.0-or-later
"""Conservative broad phase for Walk's vertical and short horizontal rays."""
from time import monotonic, perf_counter
from weakref import WeakSet

import bpy
from bpy.app.handlers import persistent
from mathutils import Vector

from .clusters import Group, TreeCache, bucket, pack
from .columns import Column, Grid, PAD, _MAX_ENTRIES
from .dynamic import DynamicGrid
from .metrics import stats
from .node_instances import Output, mesh_instance, node_instance
from .placements import Instance as _Instance, MeshTrees, proxies, proxy_hit, visibility, visibility_snapshot
from .updates import Changes, bounds, placement
from ..linking import active_rules


_ERRORS = (ReferenceError, RuntimeError, ValueError, OverflowError, KeyError)
_MISS = (False, None, None)
_MAX_RAY_MESHES = 24
_CONVERTED = {'CURVE', 'FONT', 'SURFACE', 'META'}
_index = None
_reset_reason = ""
_walkers = WeakSet()
_GRACE_SECONDS = 60.0


def walk_active(walk, enabled):
    if enabled:
        _walkers.add(walk)
    elif walk in _walkers:
        _walkers.discard(walk)
        if not _walkers and _index:
            _index.idle_since = monotonic()
            _index.upkeep = 0.0


@persistent
def _clear(*_args, reason=""):
    global _index, _reset_reason
    if not reason or _index:
        _reset_reason = reason
    _index = None


@persistent
def _load(*args):
    _walkers.clear()
    stats.reset()
    _clear()


@persistent
def _undo(*args):
    _clear(reason="Undo")


@persistent
def _redo(*args):
    _clear(reason="Redo")


@persistent
def _updated(scene, graph):
    index = _index
    if index is None or scene.as_pointer() != index.scene:
        return
    if graph is not None and graph.as_pointer() != index.graph:
        return
    # No idle timer. Only charge dependency notifications while not walking.
    idle = None if _walkers else monotonic()
    start = perf_counter() if stats.enabled else None
    reason = ""
    try:
        if index.rules:
            index.rules.placements = None
            if graph is None or graph.id_type_updated('SCENE'):
                if index.rules.hidden:
                    index.rules.dirty = True
                if graph is None or graph.id_type_updated('COLLECTION'):
                    index.rules.owners_known = False
            # Moving a child tags every ancestor for geometry, including the
            # dedicated list. Structural edits also update the scene itself.
            if (graph is None or (graph.id_type_updated('COLLECTION') and
                    (graph.id_type_updated('SCENE') or not graph.id_type_updated('OBJECT')))):
                index.rules.dirty = True
        if graph is not None and index.changes and index.changes.collect(graph):
            return
        reason = (index.changes.reason if index.changes else "") or "Dependencies"
    except _ERRORS:
        reason = "Invalid data"
    finally:
        if start is not None:
            stats.record("Collect", reason, start)
        if (idle is not None and index is _index
                and (reason or (index.changes and index.changes.notified))):
            now = monotonic()
            index.upkeep += now - idle
            if now - index.idle_since >= _GRACE_SECONDS and index.upkeep >= index.build_cost:
                _clear(reason="Wake")
    index.defer(reason)


_HANDLERS = (('load_pre', _load), ('undo_pre', _undo), ('redo_pre', _redo),
             ('depsgraph_update_post', _updated), ('frame_change_post', _updated))


def register():
    for name, callback in _HANDLERS:
        handlers = getattr(bpy.app.handlers, name)
        if callback not in handlers:
            handlers.append(callback)


def unregister():
    for name, callback in _HANDLERS:
        handlers = getattr(bpy.app.handlers, name)
        if callback in handlers:
            handlers.remove(callback)
    _clear()
    _walkers.clear()
    stats.enabled = False
    stats.reset()


class _Index:
    """One view layer at a time. Never keep evaluated RNA across updates."""
    def __init__(self, scene, graph):
        started = monotonic()
        self.scene = scene
        self.graph = graph.as_pointer()
        self.retry_after = 0.0
        self.retry_reason = ""
        self.grid = Grid()
        self.dynamic = DynamicGrid()
        self.transforms = {}
        self.cache = TreeCache()
        self.rules = active_rules(graph.scene.original)
        self.counts = None
        self.changes = None
        self.enabled = self._build(graph)
        if self.enabled:
            self.changes.snapshot = visibility_snapshot(graph)
        else:
            self.grid = None
        self.idle_since = monotonic()
        self.build_cost = max(0.000001, self.idle_since - started)
        self.upkeep = 0.0

    def defer(self, reason=""):
        # Never query partially patched grids. During structural edits and
        # large batches, use native rays until a quiet interval allows rebuild.
        self.retry_after = perf_counter() + 0.12
        self.retry_reason = reason or "Dependencies"
        if self.changes:
            self.changes.clear()

    def _build(self, graph):
        buckets = {}
        singles = []
        sources = {}
        converted = set()
        dependent = set()
        animated = set()
        placements = []
        refreshable = {}
        outputs = {}
        rules = self.rules
        layer, self.hidden = visibility(graph)
        if rules:
            rules.proxies = proxies(graph, layer, rules)
        paths = {}
        generated = MeshTrees()
        ignored = set()
        dormant = set()
        total = kept = 0
        for item in graph.object_instances:
            ob = item.object
            if self.hidden:
                root = item.parent if item.is_instance and item.parent else ob
                if root.original.session_uid in self.hidden:
                    continue
            key = placement(item, ob)
            if node_instance(item, ob):
                owner = key[2]
                if owner not in outputs:
                    outputs[owner] = Output()
                outputs[owner].append(item, ob, key, graph, rules, generated, bounds)
                continue
            if key is not None:
                placements.append(key)
            if item.is_instance:
                # A mesh can appear both directly and in a collection or
                # node instance. A change then affects multiple placements.
                if not ob.original.is_evaluated:
                    dependent.add(ob.original)
                if item.parent and not item.parent.original.is_evaluated:
                    dependent.add(item.parent.original)
            if rules:
                source = ob.original
                uid = source.session_uid
                allowed = rules.placement(item, uid, paths)
                if item.is_instance and allowed != rules.allows(uid):
                    rules.by_owner.add(uid)
            # A lattice is a control cage. Deformed meshes have their own
            # evaluated entries, including any geometry instanced by the cage.
            if ob.type in {'LIGHT', 'CAMERA', 'EMPTY', 'ARMATURE', 'LATTICE'}:
                continue
            direct = (item.show_self and ob.type == 'MESH' and not item.is_instance
                      and ob.mode == 'OBJECT' and not ob.library and not ob.is_instancer
                      and not ob.original.is_evaluated)
            if ob.type == 'MESH' and ob.mode == 'OBJECT' and not ob.data.polygons:
                # A Build or Mask modifier may start with zero faces. Retain
                # only its identity, never a fictitious box for an empty mesh.
                if direct and (not rules or allowed):
                    dormant.add(ob.original)
                continue
            if rules:
                owner = item.parent.original.session_uid if item.is_instance and item.parent else None
                # Count visible placements before packing. A direct curve
                # conversion has two records for a single visible object.
                if item.show_self and not (owner == uid and source.type in _CONVERTED):
                    total += 1
                    kept += allowed
                if not allowed:
                    if not item.is_instance and source.type == 'MESH':
                        ignored.add(source)
                    continue
            # Unknown types with reliable evaluated bounds only require
            # Blender's scene query where a ray could actually encounter them.
            mat = item.matrix_world
            try:
                left, right, bottom, top, low, high = bounds(ob, mat)
            except ValueError:
                return False
            # Keep special geometry and instances in the broad phase. Let
            # Blender resolve the entire ray if it could intersect one.
            mesh = ob.original if direct else None
            box = (left, right, bottom, top, low, high, mesh)
            # Blender can list a curve twice: the source (including its
            # control cage) and its own tessellated mesh. Use the tighter
            # bounds only for a verified, direct conversion in object space.
            if ob.type in _CONVERTED and not item.is_instance:
                sources[ob.original] = box
                continue
            if item.is_instance and item.show_self and ob.type == 'MESH' and ob.original.type == 'MESH':
                target = mesh_instance(ob, mat, graph, generated)
                singles.append((*box[:6], target))
                if (target and target.source is not None and item.parent
                        and not item.parent.original.is_evaluated
                        and ((item.parent.type == 'EMPTY' and item.parent.instance_type == 'COLLECTION')
                             or (item.parent.type == 'MESH' and not item.parent.data.polygons))):
                    refreshable.setdefault(key[2], []).append((key, singles[-1]))
                continue
            if (item.is_instance and ob.type == 'MESH' and item.show_self
                    and ob.original.type in _CONVERTED and item.parent
                    and item.parent.original == ob.original
                    and item.parent.mode == 'OBJECT' and not item.parent.modifiers
                    and not item.parent.is_instancer and not ob.original.is_evaluated
                    and mat == item.parent.matrix_world):
                converted.add(ob.original)
                singles.append((*box[:6], ob.original))
                refreshable.setdefault(key[2], []).append((key, singles[-1]))
                continue
            if mesh and (mesh.animation_data or
                         (mesh.data.shape_keys and mesh.data.shape_keys.animation_data)):
                animated.add(mesh)
                singles.append(box)
                continue
            if mesh and max(right-left, top-bottom, high-low) < 8:
                nv = len(ob.data.vertices)
                nt = len(ob.data.loops) - 2 * len(ob.data.polygons)
                if 0 < nt <= 256 and nv <= 512:
                    buckets.setdefault(bucket(box), []).append((box, nv, nt))
                    continue
            singles.append(box)
        if rules:
            rules.owners_known = True
        singles.extend(box for ob, box in sources.items() if ob not in converted)
        for items in buckets.values():
            singles.extend(pack(items))

        self.changes = Changes(singles, dependent, placements, rules, refreshable)
        self.changes.outputs = outputs
        for output in outputs.values():
            singles.extend(output.boxes)
            kept += len(output.boxes)
            total += output.total
        for source in dormant - dependent:
            self.changes.direct[source.session_uid] = None
            self.changes.meshes.bind(source.session_uid, source)
        if rules:
            for source in rules.proxies.values():
                ob = source.evaluated_get(graph)
                singles.append((*bounds(ob, ob.matrix_world), source))
                self.changes.direct[source.session_uid] = singles[-1]
            count = len(rules.proxies)
            self.counts = kept + count, total + count
            for source in ignored - dependent:
                self.changes.ignored.add(source.session_uid)
                if source.data.users == 1:
                    self.changes.ignored.add(source.data.session_uid)
                    if source.data.shape_keys:
                        self.changes.ignored.add(source.data.shape_keys.session_uid)
        for uid, box in self.changes.direct.items():
            if box is not None:
                self.changes.meshes.bind(uid, box[-1])
        animated.difference_update(dependent)
        for box in singles:
            if box[-1] in animated:
                self.dynamic.put(box)
            elif not self.grid.add(box):
                return False
        return self.grid.entries + self.dynamic.entries <= _MAX_ENTRIES

    def nearby_boxes(self, x, y):
        if self.dynamic.entries:
            return self.dynamic.column(self.grid, x, y)
        return self.grid.column(x, y)

    def cast(self, graph, boxes, resolved, origin, direction, distance):
        """Return None to request native detection, distinct from a known miss."""
        x, y, z = origin
        if direction[2]:
            x0 = x1 = x
            y0 = y1 = y
            z0, z1 = (z-distance, z) if direction[2] < 0 else (z, z+distance)
        else:
            u, v = x + direction[0]*distance, y + direction[1]*distance
            x0, x1 = (x, u) if x < u else (u, x)
            y0, y1 = (y, v) if y < v else (v, y)
            z0 = z1 = z
        if isinstance(boxes, Column):
            boxes = boxes.candidates(z0, z1)
        down = direction[2] < 0
        if not down:
            # Visit nearer walls/ceilings first. A diagonal sweep can miss
            # many boxes even when their XY ranges intersect its rectangle.
            hits = []
            for left, right, bottom, top, low, high, mesh in boxes:
                if high < z0 or low > z1 or right < x0 or left > x1 or top < y0 or bottom > y1:
                    continue
                if direction[2]:
                    entry = low - z
                else:
                    entry, end = 0.0, distance
                    if direction[0]:
                        a, b = (left-x)/direction[0], (right-x)/direction[0]
                        entry, end = max(entry, min(a,b)), min(end, max(a,b))
                    if direction[1]:
                        a, b = (bottom-y)/direction[1], (top-y)/direction[1]
                        entry, end = max(entry, min(a,b)), min(end, max(a,b))
                    if entry > end:
                        continue
                hits.append((entry, mesh))
            if len(hits) > 1:
                hits.sort(key=lambda hit: hit[0])
            candidates = hits
        else:
            # Each filtered packet retains the high-to-low column order.
            # Do not cap the depth: a real floor can be far below a void.
            candidates = ((z-high, mesh) for left,right,bottom,top,low,high,mesh in boxes
                          if low <= z and high >= z0 and left <= x <= right and bottom <= y <= top)
        best = _MISS
        for n, (entry, mesh) in enumerate(candidates):
            if entry > distance:
                break
            if mesh is None or n >= _MAX_RAY_MESHES:
                return None
            if not n:
                start, axis = Vector(origin), Vector(direction)
            if isinstance(mesh, Group):
                tree = self.cache.get(mesh, graph)
                if tree is None:
                    return None
                point, normal, _, d = tree.ray_cast(start, axis, distance)
                if point is not None and d <= distance:
                    distance = d
                    best = True, point, normal
                continue
            instance = isinstance(mesh, _Instance)
            source = mesh.source if instance else mesh
            ob = resolved.get(source)
            if ob is None and source is not None:
                ob = source.evaluated_get(graph)
                resolved[source] = ob
            transform_key = mesh if instance else mesh.session_uid
            transform = self.transforms.get(transform_key)
            if transform is None:
                world = mesh.world if instance else ob.matrix_world.copy()
                try:
                    inv = world.inverted()
                except ValueError:
                    return None
                linear = inv.to_3x3()
                transform = (world, inv, linear, linear.transposed())
                self.transforms[transform_key] = transform
            world, inv, linear, normal_map = transform
            local_axis = linear @ axis
            if instance and mesh.tree is not None:
                point, normal, _, _ = mesh.tree.ray_cast(inv @ start, local_axis.normalized(),
                                                        distance * local_axis.length)
                hit = point is not None
            else:
                hit, point, normal, _ = ob.ray_cast(inv @ start, local_axis,
                                                    distance=distance * local_axis.length)
            if hit:
                point = world @ point
                d = (point - start).length
                if d <= distance:
                    distance = d
                    best = True, point, (normal_map @ normal).normalized()
        return best


class WalkRays:
    profile = None

    def __init__(self, context):
        self.scene = context.scene
        self.layer = context.view_layer
        self.key = self.scene.as_pointer()
        self._first_query = True
        self._editing = False
        self.index_event = ("Pending", "")

    @property
    def proxy_count(self):
        return len(_index.rules.proxies) if self.collider_counts and _index.rules else 0

    @property
    def collider_counts(self):
        if _index and _index.scene == self.key and _index.graph == self.layer.depsgraph.as_pointer():
            return _index.counts
        return None

    def _build_index(self, graph, reason):
        global _index
        start = perf_counter() if self.profile else None
        _index = _Index(self.key, graph)
        if not _index.enabled:
            self.index_event = ("Native", "Index unavailable")
            if self.profile:
                self.event_ms = self.profile.record("Build failed", reason, start)
            return None
        self.index_event = ("Rebuilt" if reason else "Built", reason)
        if self.profile:
            self.event_ms = self.profile.record(*self.index_event, start)
        return _index

    def _current(self, graph):
        global _reset_reason
        # Blender can expose empty evaluated meshes for every linked user
        # during editing. Keep the pending notifications until Object Mode.
        changes = _index.changes if _index else None
        if self._first_query or self._editing or (changes and (changes.objects or changes.data or changes.refresh)):
            active = self.layer.objects.active
            self._editing = active is not None and active.mode != 'OBJECT'
            if self._editing:
                self.index_event = ("Native", "Editing")
                return None
        first, self._first_query = self._first_query, False
        # A shared list may have been edited from a different scene's graph.
        # Validate once on entry, without scanning the list on each ray.
        if (_index and _index.scene == self.key and _index.graph == graph.as_pointer()
                and _index.rules and (first or _index.rules.dirty)):
            start = perf_counter() if self.profile else None
            rules = _index.rules
            if (rules.matches(active_rules(self.scene))
                    and (not rules.hidden or rules.proxies == proxies(graph, self.layer, rules))):
                rules.dirty = False
            else:
                _clear(reason="Collision links")
            if self.profile:
                self.profile.record("Checked", "Collision links", start)
        if first and self.profile:
            reuse_start = perf_counter()
        if _index is None or _index.scene != self.key or _index.graph != graph.as_pointer():
            reason = (_reset_reason if _index is None else
                      "Scene" if _index.scene != self.key else "View layer")
            _reset_reason = ""
            return self._build_index(graph, reason)
        if _index.retry_after:
            if perf_counter() < _index.retry_after:
                self.index_event = ("Deferred", _index.retry_reason)
                return None
            return self._build_index(graph, _index.retry_reason)
        if _index.enabled:
            changes = _index.changes
            if changes.objects or changes.data or changes.check_scene:
                start = perf_counter() if self.profile else None
                count = len(changes.objects)
                detail = "Geometry" if changes.data or any(v[1] for v in changes.objects.values()) else "Transform"
                try:
                    if changes.apply(_index, graph):
                        if changes.shared:
                            detail = "Shared mesh"
                        if changes.modifier_update:
                            detail = "Modifier"
                        if changes.membership:
                            self.index_event = ("Incremental", changes.membership)
                        elif changes.shared and changes.check_kind == "Shared mesh":
                            self.index_event = ("Checked", changes.check_kind)
                        else:
                            self.index_event = ("Incremental", detail) if count else ("Checked", changes.check_kind)
                        if self.profile:
                            self.event_ms = self.profile.record(*self.index_event, start)
                        changes.filtered = ""
                        return _index
                    if changes.check_scene and _index.rules:
                        # Visibility changes affect both placement filtering
                        # and Debug View's visible collider denominator.
                        if self.profile:
                            self.profile.record("Rejected", changes.reason, start)
                        return self._build_index(graph, changes.reason)
                except _ERRORS:
                    changes.reason = "Invalid data"
                _index.defer(changes.reason)
                if self.profile:
                    self.profile.record("Rejected", _index.retry_reason, start)
                self.index_event = ("Deferred", _index.retry_reason)
                return None
            # Keep the last meaningful update on screen between ray packets.
            if first:
                self.index_event = ("Reused", changes.filtered)
                if self.profile:
                    self.event_ms = self.profile.record(*self.index_event, reuse_start)
            if changes.filtered:
                changes.filtered = ""
            changes.scene_only = True
            return _index
        self.index_event = ("Native", "Index unavailable")
        return None

    def prefetch(self, x, y, foot, height, velocity):
        # Prepare at most one bounded group per movement substep. The normal
        # path still builds synchronously on teleport or a sudden turn.
        index = _index
        if (self._editing or not index or not index.enabled or not index.grid.groups
                or index.retry_after or index.scene != self.key):
            return
        graph = self.layer.depsgraph
        changes = index.changes
        if (index.graph != graph.as_pointer() or changes.objects or changes.data or changes.check_scene
                or (index.rules and (self._first_query or index.rules.dirty))):
            return
        start = perf_counter() if self.profile else None
        self._prefetch_group(index, graph, x, y, foot, height, velocity)
        if self.profile:
            self.profile.record("Prefetch", "", start)

    @staticmethod
    def _prefetch_group(index, graph, x, y, foot, height, velocity):
        for seconds in (0.0, 0.15, 0.30):
            boxes = index.grid.column(x+velocity.x*seconds, y+velocity.y*seconds)
            for _, _, _, _, low, high, mesh in boxes.candidates(foot-1, foot+height+1):
                if (isinstance(mesh, Group) and mesh not in index.cache.trees
                        and low <= foot + height + 1 and high >= foot - 1):
                    try:
                        index.cache.get(mesh, graph)
                    except _ERRORS:
                        index.enabled = False
                    return

    def packet(self, x, y, radius, low, high):
        """Share screening for one sweep or support probe, including its full depth."""
        if radius > PAD:
            return self
        graph = self.layer.depsgraph
        try:
            index = self._current(graph)
        except _ERRORS:
            self.index_event = ("Native", "Invalid data")
            return self
        if index is None:
            return self
        column = index.nearby_boxes(x, y)
        if low == -float('inf') and column.blocks:
            # Keep deep floor probes lazy. Only scan lower blocks on a miss.
            nearby = column
        else:
            nearby = [box for box in column.candidates(low, high)
                      if box[5] >= low and box[4] <= high
                      and box[1] >= x-radius and box[0] <= x+radius
                      and box[3] >= y-radius and box[2] <= y+radius]
            if not nearby:
                return None
        resolved = {}

        def cast(origin, direction, distance):
            return self._query(index, graph, nearby, resolved, origin, direction, distance)

        return cast

    def _query(self, index, graph, boxes, resolved, origin, direction, distance):
        if boxes is not None and index.enabled:
            try:
                result = index.cast(graph, boxes, resolved, origin, direction, distance)
                if result is not None:
                    return result
            except _ERRORS:
                index.enabled = False
                self.index_event = ("Native", "Invalid data")
        return self._native(graph, origin, direction, distance)

    def _native(self, graph, origin, direction, distance):
        index = _index
        if not self._editing and index and index.scene == self.key and index.graph == graph.as_pointer():
            rules = index.rules
        else:
            rules = active_rules(self.scene)
            if rules:
                rules.proxies = proxies(graph, self.layer, rules)
        if not rules:
            return self.scene.ray_cast(graph, origin, direction, distance=distance)
        hit = rules.ray_cast(self.scene, graph, origin, direction, distance)
        if rules.proxies:
            return proxy_hit(graph, rules.proxies.values(), origin, direction, distance, hit)
        return hit

    def __call__(self, origin, direction, distance):
        graph = self.layer.depsgraph
        try:
            index = self._current(graph)
        except _ERRORS:
            self.index_event = ("Native", "Invalid data")
            index = None
        if not index or (not direction[2] and distance > PAD):
            return self._native(graph, origin, direction, distance)
        boxes = index.nearby_boxes(origin[0], origin[1])
        return self._query(index, graph, boxes, {}, origin, direction, distance)
