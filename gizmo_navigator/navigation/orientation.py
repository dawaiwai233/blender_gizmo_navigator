# SPDX-License-Identifier: GPL-3.0-or-later
from mathutils import Quaternion


class Orientation:
    """Rotation channels shared by first-person look and pivot orbit."""
    def __init__(self, context, cam):
        rv = context.region_data
        self.cam = cam
        self.rv = rv
        if cam:
            self.mode = cam.rotation_mode
            if any(cam.lock_rotation) or (self.mode in {'QUATERNION', 'AXIS_ANGLE'}
                                          and cam.lock_rotations_4d and cam.lock_rotation_w):
                raise ValueError("Camera rotation is locked")
            if self.mode == 'QUATERNION':
                self.start = cam.rotation_quaternion.copy()
                self.rotation = self.start.normalized()
            elif self.mode == 'AXIS_ANGLE':
                self.start = tuple(cam.rotation_axis_angle)
                self.rotation = Quaternion(self.start[1:], self.start[0])
            else:
                self.start = cam.rotation_euler.copy()
                self.rotation = self.start.to_quaternion()
        else:
            if rv.lock_rotation:
                raise ValueError("View rotation is locked")
            self.rotation = rv.view_rotation.copy()
            self.start = rv.view_location.copy()
        self.world = cam.matrix_world.to_quaternion() if cam else self.rotation

    def _write_orientation(self, q):
        if not self.cam:
            self.rv.view_rotation = q
        elif self.mode == 'QUATERNION':
            self.cam.rotation_quaternion = q
        elif self.mode == 'AXIS_ANGLE':
            axis, angle = q.to_axis_angle()
            self.cam.rotation_axis_angle = (angle, *axis)
        else:
            self.cam.rotation_euler = q.to_euler(self.mode, self.cam.rotation_euler)

    def _restore_orientation(self):
        if not self.cam:
            self.rv.view_rotation = self.rotation
        elif self.mode == 'QUATERNION':
            self.cam.rotation_quaternion = self.start
        elif self.mode == 'AXIS_ANGLE':
            self.cam.rotation_axis_angle = self.start
        else:
            self.cam.rotation_euler = self.start
