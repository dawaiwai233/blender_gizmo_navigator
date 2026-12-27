# SPDX-License-Identifier: GPL-3.0-or-later
import math
import bpy
from mathutils import Vector
from bpy_extras.view3d_utils import location_3d_to_region_2d


_handlers = []
DEFAULT_CENTER_COLOR = (1.0, 1.0, 1.0, 0.8)


def _attach(region, draw):
    def callback():
        context = bpy.context
        if context.region == region and context.region_data:
            draw(context, region, context.region_data)

    handle = bpy.types.SpaceView3D.draw_handler_add(callback, (), 'WINDOW', 'POST_PIXEL')
    _handlers.append(handle)
    region.tag_redraw()
    return handle


def _radial_batch(shader, profiles, n=48):
    """Concentric triangle strips with interpolated opacity at their edges."""
    from gpu_extras.batch import batch_for_shader
    circle = [(math.cos(i * math.tau / n), math.sin(i * math.tau / n)) for i in range(n)]
    positions, colors, indices = [], [], []

    def bands(stops):
        for j, (radius, rgba) in enumerate(stops):
            start = len(positions)
            positions.extend((x * radius, y * radius, 0) for x, y in circle)
            colors.extend([rgba] * n)
            if j:
                for i in range(n):
                    a, b = start + i, start + (i + 1) % n
                    indices.extend(((a - n, a, b), (a - n, b, b - n)))

    for profile in profiles:
        bands(profile)
    return batch_for_shader(shader, 'TRIS', {"pos": positions, "color": colors}, indices=indices)


def _marker_batch(shader, system, color):
    # Mix continuous UI scaling with Blender's effective pixel width. Keep
    # the edge transitions one physical pixel wide at every resolution.
    scale = max(0.5, (system.ui_scale + system.ui_line_width) * 0.5)
    shadow = (0.025, 0.025, 0.025, color[3] * 0.9)
    clear = (*shadow[:3], 0.0)
    feather = min(0.55, 0.5 * scale)
    dot = ((0, color), (2 * scale - feather, color), (2 * scale + feather, shadow),
           (3 * scale - feather, shadow), (3 * scale + feather, clear))
    ring = ((4.5 * scale - feather, clear), (4.5 * scale + feather, shadow),
           (5.5 * scale - feather, shadow), (5.5 * scale + feather, color),
           (7 * scale - feather, color), (7 * scale + feather, shadow),
           (8 * scale - feather, shadow), (8 * scale + feather, clear))
    return _radial_batch(shader, (dot, ring), max(48, math.ceil(32 * math.sqrt(scale))))


def show_center(region, pivot, prefs):
    import gpu
    shader = gpu.shader.from_builtin('SMOOTH_COLOR')
    color = DEFAULT_CENTER_COLOR
    if prefs:
        color = tuple(prefs.marker_color)
    batch = _marker_batch(shader, bpy.context.preferences.system, color)

    def draw(context, region, rv):
        point = location_3d_to_region_2d(region, rv, pivot)
        if point is None:
            return
        blend = gpu.state.blend_get()
        try:
            gpu.state.blend_set('ALPHA')
            with gpu.matrix.push_pop():
                gpu.matrix.translate(point)
                batch.draw(shader)
        finally:
            gpu.state.blend_set(blend)

    return _attach(region, draw)


def _crosshair_batch(style, color):
    import gpu
    from gpu_extras.batch import batch_for_shader

    # Use quads to keep one-pixel strokes regardless of Blender's Line Width.
    shader = gpu.shader.from_builtin('SMOOTH_COLOR')
    parts = []
    if style in {'WALK', 'CROSS', 'CROSSHAIR'}:
        if style == 'WALK':
            rects = ((0, 14, 1, 10), (14, 0, 10, 1), (0, -24, 1, 10), (-24, 0, 10, 1))
        else:
            rects = ((-12, 0, 25, 1), (0, -12, 1, 25))
        vertices = []
        for x, y, w, h in rects:
            vertices.extend(((x, y, 0), (x + w, y, 0), (x + w, y + h, 0),
                             (x, y, 0), (x + w, y + h, 0), (x, y + h, 0)))
        parts.append((0.0, batch_for_shader(shader, 'TRIS', {"pos": vertices, "color": [color] * len(vertices)})))
    if style in {'DOT', 'CIRCLE', 'CROSSHAIR'}:
        clear = (*color[:3], 0.0)
        profile = (((0, color), (1.5, color), (2.5, clear)) if style == 'DOT'
                   else ((7, clear), (8, color), (9, clear)))
        parts.append((0.5, _radial_batch(shader, (profile,))))
    return shader, parts


def show_crosshair(region, cam, style, prefs, pan=None):
    if style == 'NONE':
        return None
    import gpu
    color = tuple(prefs.crosshair_color) if prefs else (1, 1, 1, 1)
    shader, parts = _crosshair_batch(style, color)

    def draw(context, region, rv):
        if pan is not None and pan.orbit is not None:
            return
        x, y = region.width * 0.5, region.height * 0.5
        if cam:
            # Project in camera space to avoid jitter far from the world origin.
            center = sum(cam.data.view_frame(scene=context.scene), Vector()) * 0.25
            clip = rv.window_matrix @ center.to_4d()
            if clip.w:
                x *= 1 + clip.x / clip.w
                y *= 1 + clip.y / clip.w
        blend = gpu.state.blend_get()
        try:
            gpu.state.blend_set('ALPHA')
            for offset, part in parts:
                with gpu.matrix.push_pop():
                    gpu.matrix.translate((math.floor(x) + offset, math.floor(y) + offset))
                    part.draw(shader)
        finally:
            gpu.state.blend_set(blend)

    return _attach(region, draw)


def remove(handle):
    if handle in _handlers:
        bpy.types.SpaceView3D.draw_handler_remove(handle, 'WINDOW')
        _handlers.remove(handle)


def unregister():
    for handle in _handlers.copy():
        remove(handle)
