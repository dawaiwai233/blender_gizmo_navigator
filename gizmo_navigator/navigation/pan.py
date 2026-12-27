# SPDX-License-Identifier: GPL-3.0-or-later
from mathutils import Vector
from .orbit import Orbit
from .. import overlay
from ..utils.pivot import PivotDepth
from ..utils.projection import _pixel_steps, _world_to_location, set_view_center


class _Dolly:
    def __init__(self, context, cam, prefs):
        rv = context.region_data
        self.target = cam if cam else rv
        self.channel = 'location' if cam else 'view_location'
        self.start = getattr(self.target, self.channel).copy()
        if cam and any(cam.lock_location):
            raise ValueError("Camera location is locked")
        self.cam = cam
        self.prefs = prefs
        self.depth = PivotDepth()
        self.orbit = self.first_orbit = self.marker = None
        self.committed = self.moved = False
        self._begin_pan(context)

    def _begin_pan(self, context):
        cam, prefs = self.cam, self.prefs
        rv = context.region_data
        self.base = getattr(self.target, self.channel).copy()
        if cam:
            world = cam.matrix_world.to_3x3()
            to_parent = _world_to_location(cam)
            right = to_parent @ world.col[0].normalized()
            up = to_parent @ world.col[1].normalized()
            forward = to_parent @ -world.col[2].normalized()
        else:
            right = rv.view_rotation @ Vector((1, 0, 0))
            up = rv.view_rotation @ Vector((0, 1, 0))
            forward = rv.view_rotation @ Vector((0, 0, -1))
        speed = prefs.sensitivity if prefs else 1.0
        sx, sy = _pixel_steps(context, cam, self.depth.pan_depth(context, cam))
        self.right = right * (sx * speed if prefs and prefs.reverse_horizontal else -sx * speed)
        self.up = up * (-sy * speed)
        self.forward = forward * (sy * speed if prefs and prefs.reverse_depth else -sy * speed)
        self.x = self.y = self.z = 0.0

    def close(self):
        overlay.remove(self.marker)
        self.marker = None

    def set_orbit(self, context, enabled):
        if enabled == (self.orbit is not None):
            return
        # Read an up-to-date camera transform even between two redraws.
        if self.cam:
            context.view_layer.update()
        else:
            context.region_data.update()
        if enabled:
            orbit = Orbit(context, self.cam, self.prefs, self.depth)
            if not self.prefs or self.prefs.show_orbit_center:
                self.marker = overlay.show_center(context.region, orbit.pivot, self.prefs)
            self.orbit = orbit
            if self.first_orbit is None:
                self.first_orbit = orbit
        else:
            self.close()
            self.orbit = None
            self._begin_pan(context)
        self.committed |= self.moved
        self.moved = False

    def move(self, context, event, dx, dy):
        precision = self.keys.orbit_precision if self.orbit is not None else self.keys.pan_slow
        factor = 0.1 if self.keys.active(precision, event) else 1.0
        if self.keys.active(self.keys.pan_fast, event):
            factor *= 4.0
        if self.orbit is not None:
            self.moved = self.orbit.move(dx * factor, dy * factor)
            return self.committed or self.moved
        self.x += dx * factor
        if self.keys.active(self.keys.plane, event):
            self.y += dy * factor
        else:
            self.z += dy * factor
        location = tuple(a + b * self.x + c * self.y + d * self.z
                         for a, b, c, d in zip(self.base, self.right, self.up, self.forward))
        if self.cam:
            self.cam.location = location
        else:
            set_view_center(self.target, location)
        self.moved = bool(self.x or self.y or self.z)
        return self.committed or self.moved

    def restore(self):
        if self.first_orbit is not None:
            self.first_orbit._restore_orientation()
        setattr(self.target, self.channel, self.start)
