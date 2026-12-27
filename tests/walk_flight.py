"""Run with factory defaults, including the cube at the world origin."""
import math
from types import SimpleNamespace
from unittest.mock import patch

import addon_utils
import bpy
from mathutils import Quaternion, Vector

m = addon_utils.enable('bl_ext.user_default.gizmo_navigator', default_set=True)
from bl_ext.user_default.gizmo_navigator.navigation import rotate

c = bpy.context
p = c.preferences.addons[m.__package__].preferences
assert p.flight_inertia == 50
p.navigation_mode = 'FLY'
# This regression exercises the original constant-height void behavior.
p.use_ground_level = False


def near(a, b):
    assert abs(a - b) < .0001, (a, b)


w = m.gravity.Walk(c, p)
w.toggle(0, 0, 1 + p.view_height, feedback=False)
assert not w.virtual
w.horizontal.y = 4
w.step(3, 0, .01, True, 0)
assert w.state == 'GROUND' and w.virtual and not w.motion.pulse
near(w.horizontal.y, 4)
near(w.foot, 1)
w.jump()
peak = max(w.step(3, 0, .01, False, 0) for _ in range(80))
near(peak, 1 + p.view_height + p.jump_height)
assert w.state == 'GROUND' and w.motion.pulse
near(w.foot, 1)
w.step(3, 0, .01, False, .4)
w.reset_height()
near(w.step(3, 0, .3, False, 0), 1 + p.view_height)

for catch in (True, False):
    w = m.gravity.Walk(c, p)
    w.toggle(3, 0, 10, feedback=False)
    assert w.virtual
    for _ in range(10):
        w.step(0, 0, .01, True, 0)
    assert w.state == 'AIR' and not w.virtual
    if catch:
        old = w.foot
        w.step(3, 0, .01, True, 0)
        assert w.virtual and w.state == 'GROUND'
        near(w.foot, old)
    else:
        for _ in range(100):
            w.step(0, 0, .01, False, 0)
        near(w.foot, 1)
        assert w.state == 'GROUND' and not w.virtual
print('PASS virtual ground, jump, height reset, real floor priority and free fall')


def check(ctx, shift):
    rv = ctx.region_data
    rv.view_perspective = 'PERSP'
    rv.view_rotation = Quaternion((1, 0, 0), math.pi / 2)
    rv.view_location = Vector((20, 20, 10))
    rv.view_distance = 4
    look = rotate._Look(ctx, None, p)
    look.keys = m.keymap.Bindings(p)
    look.sync_timer = lambda context: None
    event = SimpleNamespace(shift=shift, alt=False, value='PRESS')
    with patch.object(rotate, 'perf_counter', return_value=look.last_time) as clock:
        def tick(n=1):
            for _ in range(n):
                clock.return_value += .01
                look.advance(ctx)

        if not shift:
            look.input(ctx, event, 'W')
            event.value = 'RELEASE'
            look.input(ctx, event, 'W')
            event.value = 'PRESS'
        look.input(ctx, event, 'W')
        look.set_speed_modifier(event)
        tick(50)
        near(look.flight_velocity.y, 8)
        lens = ctx.space_data.lens
        assert lens < 50
        look.action(ctx, look.keys.gravity)
        near(ctx.space_data.lens, lens)
        near(look.walk.horizontal.y, 8)
        tick(5)
        assert look.walk.virtual and look.walk.motion.weight > 0
        near(look.walk.horizontal.y, 8)
        look.input(ctx, event, 'Q')
        look.action(ctx, look.keys.gravity)
        assert 'Q' not in look.held
        near(look.flight_velocity.y, 8)
        tick(5)
        near(look.flight_velocity.z, 0)
        look.input(ctx, event, 'E')
        tick(3)
        height = look.walk.height
        look.action(ctx, look.keys.gravity)
        assert 'E' not in look.held and look.walk.velocity > 0
        tick(50)
        near(look.walk.height, height)
        look.input(ctx, event, 'E')
        tick()
        assert look.walk.height > height
        look.action(ctx, look.keys.jump)
        look.release_jump(ctx)
        tick(8)
        look.action(ctx, look.keys.jump)
        assert not look.walk.enabled and look.fly_up_at is not None
        tick(20)
        assert look.flight_velocity.z > 1
        look.release_jump(ctx)
        look.held.clear()
        look.flight_velocity = Vector((0, 4, 0))
        tick(3)
        near(look.flight_velocity.y, 4 / math.e)
        look.flight_velocity.y = 4
        look.held.update('WS')
        tick(3)
        assert 0 < look.flight_velocity.y < .5
        look.held.clear()
        tick(50)
        assert not look._active()
        look.restore()


area = next(a for a in c.screen.areas if a.type == 'VIEW_3D')
region = next(r for r in area.regions if r.type == 'WINDOW')
with c.temp_override(area=area, region=region):
    ctx = SimpleNamespace(region_data=c.region_data, region=region, scene=c.scene,
                          space_data=c.space_data, view_layer=c.view_layer,
                          preferences=SimpleNamespace(system=SimpleNamespace(ui_scale=1),
                                                      inputs=c.preferences.inputs))
    check(ctx, True)
    check(ctx, False)
print('PASS sprint transfer, FOV, bob, E/Q, double jump, inertia and braking')
