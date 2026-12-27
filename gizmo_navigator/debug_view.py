# SPDX-License-Identifier: GPL-3.0-or-later
"""Walk contacts in the viewport and a heading-up view of the last step."""
import math

from mathutils import Matrix, Vector

from . import overlay
from .translations import iface
from .utils.units import angle_text, height_text


_FLOOR = (0.25, 0.94, 0.57, 1)
_WALL = (1, 0.48, 0.15, 1)
_ROOF = (0.33, 0.75, 1, 1)
_TEXT = (0.95, 0.96, 1, 1)
_MUTED = (0.67, 0.71, 0.79, 1)
_INK = (0.035, 0.045, 0.065, 0.96)


def _contacts(walk, trace):
    if trace.floor_hit and not walk.virtual:
        yield _FLOOR, trace.floor_hit
    for contact in trace.walls:
        yield _WALL, contact
    if trace.roof:
        yield _ROOF, trace.roof


def _readout(walk, trace, units):
    floor = trace.floor_hit
    if walk.state == 'AIR':
        state = iface("Airborne")
    elif walk.on_level:
        state = iface("Ground Level")
    else:
        state = iface("Virtual") if walk.virtual else iface("Grounded")
    if floor and not walk.virtual:
        point, normal = floor
        if walk.state == 'AIR':
            state += "   " + height_text(units, max(0, walk.foot - point.z))
        else:
            slope = math.acos(min(1.0, abs(normal.z)))
            state += "   " + angle_text(units, slope)
    yield state, _FLOOR if floor else _TEXT
    if walk.collision:
        yield f"{iface('Wall')}  {len(trace.walls)}", _WALL if trace.walls else _MUTED
    else:
        yield iface("Collision Off"), _MUTED
    yield f"{iface('Ceiling')}  {int(bool(trace.roof))}", _ROOF if trace.roof else _MUTED
    yield f"{iface('Rays')}  {trace.rays}     {iface('Native')}  {trace.native}", _TEXT
    action, detail = trace.index_event
    text = f"{iface('Index')}  {iface(action)}"
    if detail:
        text += " · " + iface(detail)
    if action in {"Built", "Rebuilt", "Checked", "Incremental", "Reused"}:
        text += f"   {trace.event_ms:.2f} ms"
    yield text, _WALL if action in {'Deferred', 'Native'} else _TEXT
    stats = trace.profile
    text = f"{iface('Rebuilds')}  {stats.rebuilds:,}"
    if stats.last_rebuild:
        reason, ms = stats.last_rebuild
        text += f"   {iface(reason)}  {ms:.2f} ms"
    yield text, _MUTED
    if trace.compare:
        text = f"{iface('Differences')}  {stats.mismatches:,} / {stats.compared:,}"
        if stats.errors:
            text += f"   {iface('Errors')}  {stats.errors:,}"
        yield text, _WALL if stats.mismatches or stats.errors else _TEXT
    counts = trace.collider_counts
    if counts is not None:
        yield f"{iface('Colliders')}  {counts[0]:,} / {counts[1]:,}", _TEXT
        if trace.proxy_count:
            yield f"{iface('Hidden Proxies')}  {trace.proxy_count:,}", _TEXT


def _project(matrix, point, width, height):
    clip = matrix @ point.to_4d()
    if clip.w <= 0 or abs(clip.z) > clip.w:
        return None
    return Vector(((1 + clip.x/clip.w)*width/2, (1 + clip.y/clip.w)*height/2))


def show(region, walk):
    import blf
    import gpu
    from gpu_extras.batch import batch_for_shader

    trace = walk.probe.debug
    shader = gpu.shader.from_builtin('SMOOTH_COLOR')
    solid = gpu.shader.from_builtin('UNIFORM_COLOR')
    quad = batch_for_shader(solid, 'TRI_FAN', {'pos': [(0,0,0),(1,0,0),(1,1,0),(0,1,0)]})
    arrow = batch_for_shader(solid, 'TRIS', {'pos': [(-5,31,0),(0,37,0),(5,31,0)]})
    dots = {}
    for color in (_FLOOR, _WALL, _ROOF):
        dots[color] = overlay._radial_batch(shader, ((
            (0,color), (3.3,color), (4,_INK), (5,_INK), (6,(*_INK[:3],0))),))
    body = overlay._radial_batch(shader, ((
        (0,(0.13,0.16,0.22,1)), (26,(0.13,0.16,0.22,1)),
        (26.5,_MUTED), (27.5,_MUTED), (28,(*_MUTED[:3],0))),))

    def shape(batch, x, y, w=1, h=1, color=None, rotation=0):
        with gpu.matrix.push_pop():
            gpu.matrix.translate((x,y))
            if rotation:
                gpu.matrix.multiply_matrix(Matrix.Rotation(rotation, 4, 'Z'))
            gpu.matrix.scale((w,h,1))
            if color:
                solid.bind()
                solid.uniform_float("color",color)
                batch.draw(solid)
            else:
                batch.draw(shader)

    def draw(context, region, rv):
        if not walk.enabled:
            return
        width, height = region.width, region.height
        scale = context.preferences.system.ui_scale
        units = context.scene.unit_settings
        lines = list(_readout(walk,trace,units))
        # Region coordinates are window-relative. Only subtract the part of
        # an overlapping sidebar that actually covers this viewport.
        right_edge, bottom = width, 0
        for r in context.area.regions:
            if r.type == 'UI' and r.width > 1 and r.x < region.x + width <= r.x + r.width:
                right_edge = max(0, r.x - region.x)
            elif r.type in {'HEADER','TOOL_HEADER','ASSET_SHELF','ASSET_SHELF_HEADER'} and r.y < region.y+height/2:
                bottom = max(bottom, r.y + r.height - region.y)
        blf.size(0, max(9,round(12*scale)))
        w = max(240*scale, 100*scale + max(blf.dimensions(0,t)[0] for t,_ in lines))
        x0, y0 = max(0, right_edge - w - 12*scale), bottom + 14*scale
        forward = (rv.view_rotation @ Vector((0,0,-1))).xy
        if forward.length_squared < 1e-6:
            forward = (rv.view_rotation @ Vector((0,1,0))).xy
        forward.normalize()
        right = Vector((forward.y,-forward.x))
        center = Vector(walk.position)
        radius = max(walk.body.radius,walk.probe.radius,0.001)
        projection = rv.perspective_matrix
        blend = gpu.state.blend_get()
        try:
            gpu.state.blend_set('ALPHA')
            panel_height = (16 + 18*len(lines)) * scale
            shape(quad,x0,y0,w,panel_height,_INK)
            cx, cy = x0+43*scale, y0+panel_height/2
            ring = 27*walk.body.radius/radius if walk.collision else 0
            if ring:
                shape(body,cx,cy,scale*ring/27,scale*ring/27)
            shape(arrow,cx,cy,scale,scale,_TEXT)
            for text_row, (text,color) in enumerate(lines):
                blf.position(0,x0+88*scale,y0+panel_height-(23+18*text_row)*scale,0)
                blf.color(0,*color)
                blf.draw(0,text)
            for color,(point,normal) in _contacts(walk,trace):
                offset = point.xy - center
                dx,dy = right.dot(offset),forward.dot(offset)
                ratio = scale * min(27/radius, 34/max(offset.length,1e-6))
                shape(dots[color],cx+dx*ratio,cy+dy*ratio,scale,scale)
                # Project markers after all camera motion. No scene queries in draw.
                pos = _project(projection,point,width,height)
                if pos is None or not (0 <= pos.x <= width and 0 <= pos.y <= height):
                    continue
                tip = _project(projection,point+normal*0.08,width,height)
                if tip is not None and (tip-pos).length > 1:
                    delta = tip-pos
                    angle = math.atan2(delta.y,delta.x)
                    shape(quad,*pos,18*scale,2*scale,color,angle)
                shape(dots[color],*pos,1.25*scale,1.25*scale)
        finally:
            gpu.state.blend_set(blend)

    return overlay._attach(region,draw)
