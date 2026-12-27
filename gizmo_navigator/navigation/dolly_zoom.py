# SPDX-License-Identifier: GPL-3.0-or-later
"""A fixed depth reference for one uninterrupted Dolly Zoom segment."""
from typing import NamedTuple
from mathutils import Vector

from ..utils.pivot import _object_center, _selection_center
from ..utils.projection import CenterRay, _world_to_location


class Frame(NamedTuple):
    lens: float
    location: Vector
    distance: float


class DollyZoom:
    def __init__(self, context, cam, base, target, selection_cache, resume=None):
        self.base = base
        self.target = target
        self.active_name = None
        self.axis = None
        if cam:
            if not cam.is_editable or any(cam.lock_location):
                raise ValueError("Unlock the camera location to use Dolly Zoom")
            if any(not con.mute and con.influence and con.is_valid for con in cam.constraints):
                raise ValueError("Dolly Zoom requires a camera without active constraints")
            context.view_layer.update()
        else:
            if not context.region_data.is_perspective:
                raise ValueError("Dolly Zoom requires a perspective view")
            if context.space_data.lock_object or context.space_data.lock_cursor:
                raise ValueError("Unlock the view to use Dolly Zoom")

        ray = CenterRay(context, cam)
        if resume is not None:
            # A temporary ordinary zoom must retain the original hit and label.
            self.target, point = resume.target, resume.point
            self.active_name = resume.active_name
        else:
            point = None
            if target == 'SELECTION':
                # Only cache the world-space selection within this gesture.
                # Re-evaluate visibility and depth after each target change.
                if target not in selection_cache:
                    selection_cache[target] = _selection_center(context, cam)
                point = selection_cache[target]
                if point is None or ray.depth(point) <= ray.near:
                    obj = context.active_object
                    if (obj and obj != cam and obj.visible_get(
                            view_layer=context.view_layer, viewport=context.space_data)):
                        center = _object_center(obj)
                        if ray.depth(center) > ray.near:
                            point = center
                            self.target = 'ACTIVE'
                            self.active_name = obj.name
            elif target == 'SURFACE':
                point = ray.surface(context)
            if point is None or ray.depth(point) <= ray.near:
                point = context.scene.cursor.location.copy()
                self.target = 'CURSOR'
            if ray.depth(point) <= ray.near:
                self.target = 'VIEW'
                point = ray.at(max(ray.default, ray.near * 2))
        self.point = point
        self.depth = ray.depth(point)
        if cam:
            self.axis = _world_to_location(cam) @ ray.forward
        else:
            # Keep the eye fixed until the first change. At that point rebase
            # Blender's orbit distance to the target plane, even off axis.
            self.center = ray.origin + ray.forward * self.depth

    def frame(self, lens):
        if lens == self.base.lens:
            return self.base
        # Projected scale is proportional to focal length / axial depth.
        distance = self.depth * (lens / self.base.lens)
        if self.axis is not None:
            location = self.base.location + self.axis * (self.depth - distance)
            return Frame(lens, location, self.base.distance)
        return Frame(lens, self.center, distance)
