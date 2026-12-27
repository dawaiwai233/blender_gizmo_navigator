# SPDX-License-Identifier: GPL-3.0-or-later
from mathutils import Vector

from .projection import CenterRay


def _history_vertices(mesh, count):
    """Accept a short history only when it accounts for the entire selection."""
    import bmesh
    budget = 256
    if count > budget:
        return None
    vertices = set()
    for element in mesh.select_history:
        if not element.is_valid or not element.select or element.hide:
            return None
        parts = (element,) if isinstance(element, bmesh.types.BMVert) else element.verts
        budget -= len(parts)
        if budget < 0:
            return None
        for v in parts:
            if not v.select or v.hide:
                return None
            vertices.add(v)
        if len(vertices) == count:
            return vertices
    return None


def _object_points(obj):
    matrix = obj.matrix_world
    if obj.type in {'MESH', 'CURVE', 'SURFACE', 'FONT', 'META', 'VOLUME', 'POINTCLOUD'}:
        bounds = obj.bound_box
        if any(tuple(co) != (-1, -1, -1) for co in bounds):
            for co in bounds:
                yield matrix @ Vector(co)
            return
    yield matrix.translation.copy()


def _selection_points(context, cam):
    if context.mode == 'EDIT_MESH':
        import bmesh
        for obj in context.objects_in_mode:
            count = obj.data.total_vert_sel
            if not count:
                continue
            mesh = bmesh.from_edit_mesh(obj.data)
            matrix = obj.matrix_world
            history = _history_vertices(mesh, count)
            if history is not None:
                for v in history:
                    yield matrix @ v.co
                continue
            for v in mesh.verts:
                if v.select and not v.hide:
                    yield matrix @ v.co
                    count -= 1
                    if not count:
                        break
    elif context.mode == 'POSE':
        for bone in context.selected_pose_bones or ():
            yield bone.id_data.matrix_world @ bone.head
            yield bone.id_data.matrix_world @ bone.tail
    else:
        for obj in context.selected_objects:
            if obj == cam:
                continue
            yield from _object_points(obj)


def _bounds_center(points):
    first = next(points, None)
    if first is None:
        return None
    # Accumulate world-space extrema without repeated RNA/vector writes.
    # A rotated local bounding box cannot replace the selected vertices.
    xmin, ymin, zmin = xmax, ymax, zmax = first
    for x, y, z in points:
        if x < xmin:
            xmin = x
        elif x > xmax:
            xmax = x
        if y < ymin:
            ymin = y
        elif y > ymax:
            ymax = y
        if z < zmin:
            zmin = z
        elif z > zmax:
            zmax = z
    return Vector(((xmin + xmax) * 0.5, (ymin + ymax) * 0.5, (zmin + zmax) * 0.5))


def _selection_center(context, cam):
    return _bounds_center(_selection_points(context, cam))


def _object_center(obj):
    return _bounds_center(_object_points(obj))


class PivotDepth:
    """Carry depth, never an old off-center pivot, between segments of a drag."""
    def __init__(self):
        self.reference = None

    def _sample(self, context, ray):
        point = ray.surface(context)
        if point is None:
            depth = ray.depth(self.reference) if self.reference is not None else ray.default
            point = ray.at(depth if ray.near < depth < ray.far else ray.default)
        self.reference = point
        return point

    def pan_depth(self, context, cam):
        if not context.region_data.is_perspective:
            return 1.0
        ray = CenterRay(context, cam)
        return ray.depth(self._sample(context, ray))

    def resolve(self, context, cam, mode):
        if mode == 'CURSOR':
            return context.scene.cursor.location.copy()
        if mode == 'SELECTION' or (mode == 'AUTO' and context.preferences.inputs.use_rotate_around_active):
            center = _selection_center(context, cam)
            if center is not None:
                return center
        ray = CenterRay(context, cam)
        if mode == 'VIEW':
            return ray.at(ray.default)
        return self._sample(context, ray)
