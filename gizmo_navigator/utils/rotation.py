# SPDX-License-Identifier: GPL-3.0-or-later
import math
from mathutils import Quaternion, Vector


def _trackball_delta(x, y, size, sensitivity):
    """Centered virtual trackball for the axis gizmo, with a hyperbolic rim."""
    radius = 1.1
    distance = 2.0 * math.hypot(x, y) / size
    if distance < radius / math.sqrt(2):
        z = math.sqrt(radius * radius - distance * distance)
    else:
        z = 0.5 * radius * radius / distance
    chord = math.hypot(distance, radius - z)
    # Look toward the pointer: camera forward is -Z, screen up is +Y.
    return Quaternion((y, -x, 0), sensitivity * math.pi * chord / (2 * radius))


def _turntable_up(world_rotation):
    """Express the rolled turntable axis in the camera's starting frame."""
    up = world_rotation.inverted() @ Vector((0, 0, 1))
    # Keep the optical-axis component, rotating the whole in-plane component
    # onto +Y. hypot is equivalent to sqrt(1 - z*z) without cancellation near poles.
    return Vector((0.0, math.hypot(up.x, up.y), up.z)).normalized()
