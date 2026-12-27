# SPDX-License-Identifier: GPL-3.0-or-later
"""Walk visibility, hidden mesh proxies and evaluated procedural instances."""
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def auxiliary(ob):
    # Emitters can change the set of colliders, including nested instances.
    return ob.type in {'EMPTY', 'CAMERA', 'LIGHT'} and not ob.is_instancer


def visibility_snapshot(graph):
    """Return plain IDs and layer flags, or None to require a full check."""
    context = bpy.context
    try:
        if (context.scene != graph.scene.original
                or context.view_layer.depsgraph.as_pointer() != graph.as_pointer()):
            return None
        # Strip local view and viewport object filters. Otherwise a hidden
        # object outside the current viewport could escape validation.
        with context.temp_override(area=None, region=None):
            if context.area is not None or context.space_data is not None:
                return None
            objects = context.visible_objects
            if objects is None:
                return None
            ids = tuple(ob.session_uid for ob in objects)
            if 0 in ids:
                return None
            branches = []
            stack = [context.view_layer.layer_collection]
            while stack:
                branch = stack.pop()
                branches.append((branch.collection.session_uid, branch.exclude, branch.hide_viewport))
                if not branch.exclude:
                    stack.extend(branch.children)
            return graph.scene.frame_current_final, tuple(branches), ids
    except (AttributeError, ReferenceError, RuntimeError, TypeError, ValueError, KeyError):
        return None


def visibility(graph):
    scene = graph.scene.original
    layer = scene.view_layers[graph.view_layer.name]
    hidden = set()
    stack = [layer.layer_collection]
    while stack:
        branch = stack.pop()
        if branch.exclude:
            continue
        if branch.hide_viewport:
            # A second, visible collection can still expose the same object.
            hidden.update(ob.session_uid for ob in branch.collection.all_objects
                          if not auxiliary(ob) and not ob.visible_get(view_layer=layer))
        else:
            stack.extend(branch.children)
    return layer, hidden


def proxies(graph, layer, rules):
    if not rules or not rules.hidden or not rules.only:
        return {}
    result = {}
    # A list can be shared across scenes. Never pull remote members or
    # objects used solely as instance sources into the scene at their origin.
    for ob in graph.scene.original.objects:
        uid = ob.session_uid
        if (uid not in rules.included or uid in rules.excluded or ob.type != 'MESH'
                or ob.mode != 'OBJECT' or ob.is_instancer or ob.visible_get(view_layer=layer)):
            continue
        evaluated = ob.evaluated_get(graph)
        if evaluated.is_evaluated and evaluated.type == 'MESH' and evaluated.data.polygons:
            result[uid] = ob
    return result


def proxy_hit(graph, objects, origin, direction, distance, best):
    """Scene.ray_cast omits hidden meshes. Compare in world distance."""
    start, axis = Vector(origin), Vector(direction).normalized()
    if best[0]:
        distance = min(distance, (best[1] - start).length)
    for source in objects:
        try:
            ob = source.evaluated_get(graph)
            if not ob.is_evaluated:
                continue
            world = ob.matrix_world
            inv = world.inverted()
            linear = inv.to_3x3()
            local = linear @ axis
            hit, point, normal, face = ob.ray_cast(inv @ start, local, distance=distance * local.length)
            if hit:
                point = world @ point
                depth = (point - start).length
                if depth <= distance:
                    distance = depth
                    best = True, point, (linear.transposed() @ normal).normalized(), face, source, world.copy()
        except (ValueError, ReferenceError, RuntimeError):
            continue
    return best


class Instance:
    """Use the source's local ray tree with this placement's transform."""
    __slots__ = ('source', 'world', 'tree')

    def __init__(self, source, matrix, tree=None):
        self.source = source
        self.world = matrix.copy()
        self.tree = tree


class MeshTrees:
    """Small generated meshes may differ from their host's evaluated data.
    Copy one tree per distinct evaluated mesh, within a bounded build budget.
    The pointer lookup is local to one pass through object_instances.
    """
    def __init__(self):
        self.trees = {}
        self.remaining = 200_000

    def get(self, mesh):
        key = mesh.as_pointer()
        if key not in self.trees:
            size = len(mesh.vertices) + len(mesh.loops)
            if not mesh.polygons or size > self.remaining or len(self.trees) >= 256:
                return None
            self.remaining -= size
            self.trees[key] = BVHTree.FromPolygons(
                [v.co[:] for v in mesh.vertices],
                [t.vertices[:] for t in mesh.loop_triangles], all_triangles=True)
        return self.trees[key]
