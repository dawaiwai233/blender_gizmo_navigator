# SPDX-License-Identifier: GPL-3.0-or-later
from mathutils import Quaternion

from .orientation import Orientation
from ..utils.projection import _world_to_location, set_view_center
from ..utils.rotation import _trackball_delta, _turntable_up


class Orbit(Orientation):
    """Rigidly rotate both eye and orientation about one world-space point."""
    def __init__(self, context, cam, prefs, depth):
        super().__init__(context, cam)
        self.pivot = depth.resolve(context, cam, prefs.orbit_pivot if prefs else 'AUTO')
        if cam:
            self.location = cam.location.copy()
            self.arm = cam.matrix_world.translation - self.pivot
            self.to_parent = _world_to_location(cam)
        else:
            # Rotating the view target rotates the eye by the same amount
            # while preserving view_distance, including in orthographic views.
            self.arm = self.start - self.pivot

        inputs = context.preferences.inputs
        method = prefs.orbit_method if prefs else 'FOLLOW'
        speed = prefs.orbit_speed if prefs else 1.0
        self.trackball = (inputs.view_rotate_method if method == 'FOLLOW' else method) == 'TRACKBALL'
        if self.trackball:
            self.size = max(1, min(context.region.width, context.region.height) - 1)
            self.rate = inputs.view_rotate_sensitivity_trackball * speed
        else:
            self.up = _turntable_up(self.world)
            self.rate = inputs.view_rotate_sensitivity_turntable * speed / context.preferences.system.ui_scale
        self.x = self.y = 0.0

    def move(self, dx, dy):
        self.x += dx
        self.y += dy
        if not (self.x or self.y):
            self._restore_orientation()
            if self.cam:
                self.cam.location = self.location
            else:
                set_view_center(self.rv, self.start)
            return False
        if self.trackball:
            q = _trackball_delta(self.x, self.y, self.size, self.rate)
        else:
            q = (Quaternion(self.up, -self.x * self.rate)
                 @ Quaternion((1, 0, 0), self.y * self.rate))
        self._write_orientation((self.rotation @ q).normalized())
        delta = (self.world @ q @ self.world.inverted()).normalized()
        if self.cam:
            self.cam.location = self.location + self.to_parent @ (delta @ self.arm - self.arm)
        else:
            set_view_center(self.rv, self.pivot + delta @ self.arm)
        return True
