# SPDX-License-Identifier: GPL-3.0-or-later
import math
from mathutils import Matrix, Vector


def set_view_center(rv, center):
    """Move the free viewport without a costly view_location update per event."""
    if rv.lock_rotation:
        # Preserve Blender's built-in synchronization for locked quad views.
        rv.view_location = center
        return
    # Assigning even an unchanged view_location can stall playback in a
    # large scene. view_matrix sets the same offset. Isolate the translation
    # to avoid losing precision to rotation and a large orbit distance.
    translation = Matrix.Translation(-Vector(center))
    rotation = rv.view_rotation.copy()
    distance = rv.view_distance
    try:
        rv.view_distance = 0
        rv.view_matrix = translation
    finally:
        rv.view_rotation = rotation
        rv.view_distance = distance


class CenterRay:
    """A frame-center ray parameterized by distance along the optical axis."""
    def __init__(self, context, cam):
        rv = context.region_data
        data = cam.data if cam else context.space_data
        self.near, self.far = data.clip_start, data.clip_end
        if cam:
            basis = cam.matrix_world.to_3x3().normalized()
            self.origin = cam.matrix_world.translation.copy()
            self.forward = -basis.col[2]
            frame = sum(data.view_frame(scene=context.scene), Vector()) * 0.25
            if data.type == 'ORTHO':
                self.origin += basis @ Vector((frame.x, frame.y, 0))
                self.direction = self.forward
            else:
                self.direction = (basis @ frame).normalized()
            depth = self.depth(rv.view_location)
            self.default = depth if depth > self.near else max(data.dof.focus_distance, self.near)
        else:
            self.forward = self.direction = rv.view_rotation @ Vector((0, 0, -1))
            self.origin = rv.view_location - self.forward * rv.view_distance
            self.default = abs(rv.view_distance)
            if not rv.is_perspective:
                # Free orthographic views clip symmetrically about the view center.
                self.near, self.far = rv.view_distance - self.far, rv.view_distance + self.far
        self.cosine = max(self.direction.dot(self.forward), 1e-8)

    def depth(self, point):
        return (point - self.origin).dot(self.forward)

    def at(self, depth):
        return self.origin + self.direction * (depth / self.cosine)

    def surface(self, context):
        hit, point, *_ = context.scene.ray_cast(
            context.evaluated_depsgraph_get(), self.at(self.near), self.direction,
            distance=max(0.0, self.far - self.near) / self.cosine)
        return point if hit else None


def _reference_depth(context, cam):
    # Sample only at the start of each segment to avoid jumps at silhouettes.
    ray = CenterRay(context, cam)
    point = ray.surface(context)
    return ray.depth(point) if point is not None else ray.default


def _pixel_steps(context, camera, reference=None):
    rv = context.region_data
    region = context.region
    projection = rv.window_matrix
    depth = 1.0
    if rv.is_perspective:
        depth = _reference_depth(context, camera) if reference is None else reference
    # The projection already includes viewport size, lens, camera zoom and UI scaling.
    # Use the vertical pixel pitch for dollying along Z instead of panning along Y.
    return (2 * depth / (region.width * abs(projection[0][0])),
            2 * depth / (region.height * abs(projection[1][1])))


def _look_projection_scale(rv, region):
    """Match small on-screen turns to Blender's 50 mm perspective viewport."""
    if not rv.is_perspective:
        return 1.0
    # The free viewport fits a 36 mm sensor to the longer side with 2x view
    # plane zoom. Compare focal lengths in pixels to include camera framing.
    reference_px = max(region.width, region.height) * 50.0 / 72.0
    projection = rv.window_matrix
    focal_px = 0.5 * math.hypot(region.width * projection[0][0],
                                region.height * projection[1][0])
    return reference_px / max(reference_px, focal_px) if reference_px > 0.0 else 1.0


def _world_to_location(cam):
    # Convert world displacement to location channels, including parent inverse.
    try:
        return cam.matrix_basis.to_3x3() @ cam.matrix_world.to_3x3().inverted()
    except ValueError:
        raise ValueError("Camera transform has zero scale") from None
