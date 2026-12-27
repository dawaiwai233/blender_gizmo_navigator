"""Factory scene. Keep a pre-existing index across node output changes."""
import addon_utils
import bpy
from time import perf_counter

m = addon_utils.enable('bl_ext.user_default.gizmo_navigator', default_set=True)
sp = m.spatial
c = bpy.context
scene, layer, host = c.scene, c.view_layer, c.object
for i in range(1199):
    clone = host.copy()
    clone.location = (4*(i % 50), 4+4*(i // 50), 0)
    scene.collection.objects.link(clone)
layer.update()
r = sp.WalkRays(c)
down = (0, 0, -1)
r((0, 4, 10), down, 20)
idx = sp._index
far = idx.grid.column(80, 48)


def check(label, *expected):
    layer.update()
    start = perf_counter()
    for x, z in zip([0, 4, 8, 12, 16], expected, strict=True):
        origin = (x + .07, .12, 10)
        result = r(origin, down, 20)
        if not x:
            print(label, r.index_event, round(1000*(perf_counter()-start), 3))
        ref = scene.ray_cast(layer.depsgraph, origin, down, distance=20)
        assert result[0] == ref[0] == (z is not None), (label, x, result, ref)
        assert len(result) == 3, (label, result)
        if z is not None:
            assert abs(result[1].z - z) < 1e-4 and (result[1]-ref[1]).length < 1e-4
    assert idx is sp._index and not idx.retry_after and idx.grid.column(80, 48) is far
    assert len(idx.dynamic.boxes) <= 2
    assert r((0, 4, 10), down, 20)[1].z == 1


md = host.modifiers.new('Test', 'NODES')
check('blank', 1, None, None, None, None)
tree = bpy.data.node_groups.new('Test', 'GeometryNodeTree')
for direction in ['INPUT','OUTPUT']:
    tree.interface.new_socket(name='Geometry', in_out=direction, socket_type='NodeSocketGeometry')
n, link = tree.nodes.new, tree.links.new
source = n('NodeGroupInput').outputs[0]
out = n('NodeGroupOutput').inputs[0]
link(source, out)
md.node_group = tree
check('pass', 1, None, None, None, None)
host['test'] = 1
host.update_tag()
check('property', 1, None, None, None, None)
cube = n('GeometryNodeMeshCube')
cube.inputs['Size'].default_value = (1, 1, 4)
link(cube.outputs[0], out)
check('mesh', 2, None, None, None, None)
tree.links.remove(out.links[0])
check('empty', None, None, None, None, None)
line = n('GeometryNodeMeshLine')
line.inputs['Count'].default_value = 2
line.inputs['Start Location'].default_value = (4, 0, 0)
line.inputs['Offset'].default_value = (4, 0, 0)
inst = n('GeometryNodeInstanceOnPoints')
link(line.outputs[0], inst.inputs['Points'])
link(cube.outputs[0], inst.inputs['Instance'])
link(inst.outputs[0], out)
check('instances', None, 2, 2, None, None)
line.inputs['Count'].default_value = 3
check('more', None, 2, 2, 2, None)
join = n('GeometryNodeJoinGeometry')
link(source, join.inputs[0])
link(inst.outputs[0], join.inputs[0])
link(join.outputs[0], out)
check('mixed', 1, 2, 2, 2, None)
cube.inputs['Size'].default_value = (1, 1, 6)
check('shape', 1, 3, 3, 3, None)
host.location.x = 4
check('moved', None, 1, 3, 3, 3)
line.inputs['Count'].default_value = 1
check('fewer', None, 1, 3, None, None)
# Also test an index originally built from a mixed output.
sp._clear()
idx = r._current(layer.depsgraph)
far = idx.grid.column(80, 48)
cube.inputs['Size'].default_value = (1, 1, 5)
check('fresh mixed', None, 1, 2.5, None, None)
md.show_viewport = False
check('disable', None, 1, None, None, None)
md.show_viewport = True
check('enable', None, 1, 2.5, None, None)
host.hide_set(True)
check('hide', None, None, None, None, None)
host.hide_set(False)
check('show', None, 1, 2.5, None, None)
host.modifiers.remove(md)
check('remove', None, 1, None, None, None)
assert not idx.changes.outputs
print("PASS shared, mesh, empty, instanced, mixed and cached positions")
addon_utils.disable(m.__package__, default_set=True)
