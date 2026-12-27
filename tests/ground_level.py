"""Run with factory defaults and an isolated preferences directory."""
import addon_utils
import bpy

m = addon_utils.enable('bl_ext.user_default.gizmo_navigator', default_set=True)
from bl_ext.user_default.gizmo_navigator import debug_view
c = bpy.context
prefs = c.preferences.addons[m.__package__].preferences
assert prefs.use_ground_level and prefs.ground_level == 0
assert prefs.bl_rna.properties['ground_level'].unit == 'LENGTH'
prefs.collision_debug = True
units = c.scene.unit_settings
for x, z in [(5, -1), (10, -3), (15, 20)]:
    bpy.ops.mesh.primitive_plane_add(size=2, location=(x, 0, z))
c.view_layer.update()


def enter(x, z):
    w = m.gravity.Walk(c, prefs)
    w.toggle(x, 0, z, feedback=False)
    return w


def near(a, b):
    assert abs(a - b) < .0001, (a, b)


def settle(w, x, foot, tag):
    for _ in range(250):
        z = w.step(x, 0, .01, x != w.position[0], 0)
    assert w.state == 'GROUND'
    near(foot, w.foot)
    near(z, foot + w.height)
    label = next(debug_view._readout(w, w.probe.debug, units))[0]
    assert label.startswith(tag), (tag, label)


w = enter(30, 10)
assert w.state == 'AIR'
settle(w, 30, 0, 'Ground Level')
w.jump()
assert w.step(30, 0, .01, False, 0) > prefs.view_height
settle(w, 30, 0, 'Ground Level')
w.step(30, 0, .01, False, .5)
w.reset_height()
settle(w, 30, 0, 'Ground Level')
w = enter(30, .5)
near(w.eye_height + w.foot, .5)
assert w.ease > 0
settle(w, 30, 0, 'Ground Level')
w = enter(15, 21.6)
settle(w, 15, 20, 'Grounded')
w.jump()
settle(w, 30, 0, 'Ground Level')
w = enter(15, 21.6)
w.step(30, 0, .01, True, 0)
assert w.state == 'AIR'
settle(w, 30, 0, 'Ground Level')
settle(w, 10, -3, 'Grounded')
settle(enter(10, 8), 10, -3, 'Grounded')
settle(enter(30, -.1), 30, -.1-prefs.view_height, 'Virtual')
w = enter(5, .6)
settle(w, 5, -1, 'Grounded')
settle(w, 30, -1, 'Virtual')
w.jump()
peak = max(w.step(30, 0, .01, False, 0) - w.height for _ in range(35))
assert peak > 0
settle(w, 30, -1, 'Virtual')
for level in (-2.5, 2.5):
    prefs.ground_level = level
    settle(enter(30, 12), 30, level, 'Ground Level')
    settle(enter(30, level-.1), 30, level-.1-prefs.view_height, 'Virtual')
    settle(enter(0, 6), 0, 1, 'Grounded')
prefs.use_ground_level = False
settle(enter(30, 10), 30, 10-prefs.view_height, 'Virtual')
bpy.ops.preferences.gizmo_navigator_restore_settings()
assert prefs.use_ground_level and prefs.ground_level == 0
print('PASS Ground Level: entry, roof, basement, void, jump, reset, custom Z, off, defaults')
addon_utils.disable(m.__package__, default_set=True)
