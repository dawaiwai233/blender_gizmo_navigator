"""Test the live addon on factory startup, no user files."""
import bpy, addon_utils
from time import perf_counter
c=bpy.context
s,l=c.scene,c.view_layer
m=addon_utils.enable('bl_ext.user_default.gizmo_navigator',default_set=True)
sp=m.spatial
r=sp.WalkRays(c)
o=c.object
mesh=o.data
for i in range(1199):
    ob=o.copy()
    ob.location.x=4*(i%50+1)
    ob.location.y=4*(i//50)
    s.collection.objects.link(ob)
    ob.select_set(False)
l.update()
def ray(x=0, y=0):
    a=r((x,y,5),(0,0,-1),12)
    b=s.ray_cast(l.depsgraph,(x,y,5),(0,0,-1),distance=12)
    assert a[0]==b[0] and (not b[0] or (a[1]-b[1]).length<.0001),(a,b)
    return a

ray()
idx=sp._index
def check(label):
    l.update()
    t=perf_counter()
    a=ray()
    print(label,r.index_event,round((perf_counter()-t)*1000,3),len(idx.dynamic.boxes))
    assert sp._index is idx and not idx.retry_after and len(a)==3
    ray(4);ray(8);ray(100,20)
o['A']=1
o.update_tag()
check('object property')
con=o.constraints.new('LIMIT_LOCATION')
check('constraint')
ar=o.modifiers.new('Copies','ARRAY')
check('array')
assert ray(2)[0] and not ray(6)[0]
ar.relative_offset_displace.x=-1
check('array reverse')
assert not ray(2)[0] and ray(-2)[0]
o.modifiers.remove(ar)
check('remove')
assert not ray(-2)[0]
mesh.materials.append(bpy.data.materials.new('Surface'))
check('material')
mesh['A']=2
mesh.update_tag()
check('property')
for dom in ['POINT','EDGE','FACE']:
    mesh.attributes.new('Test'+dom,'FLOAT',dom)
    check(dom)
vg=o.vertex_groups.new(name='weights')
check('group')
mod=o.modifiers.new('Move','DISPLACE')
mod.vertex_group=vg.name
mod.direction='Z'
mod.mid_level=0
mod.strength=1
check('deform')
vg.add([v.index for v in mesh.vertices],1,'REPLACE')
check('weights')
assert ray()[1].z==2 and ray(4)[1].z==1
o.modifiers.clear()
check('clear')
for poly in mesh.polygons:poly.use_smooth=True
mesh.normals_split_custom_set([(0.6,0,.8)]*len(mesh.loops))
mesh.update()
check('normals')
assert ray()[2].z>.999 and mesh.corner_normals[mesh.polygons[5].loop_start].vector.z<.9
bpy.ops.mesh.customdata_custom_splitnormals_clear()
check('clear normals')
assert len(idx.dynamic.boxes)<10
bpy.ops.object.mode_set(mode='EDIT')
l.update()
assert r._current(l.depsgraph) is None and not idx.retry_after
bpy.ops.object.mode_set(mode='OBJECT')
check('exit edit')
for v in mesh.vertices:v.co.z*=2
mesh.update()
check('real geometry')
assert ray()[1].z==2 and ray(4)[1].z==2
print('PASS shared')
sp._clear()
slats=[]
for i in range(15):
    ob=o.copy()
    ob.scale.y=.01
    ob.location=(-20,i*.05,0)
    s.collection.objects.link(ob)
    slats.append(ob)
l.update()
assert ray(-20)[1].z==2
idx=sp._index
uid=slats[0].session_uid
before=idx.changes.grouped[uid][-1]
assert before in idx.cache.trees
for v in mesh.vertices:v.co.z*=1.5
mesh.update()
l.update()
assert ray(-20)[1].z==3
assert sp._index is idx and not idx.retry_after and before not in idx.cache.trees
assert idx.changes.grouped[uid][-1] in idx.cache.trees
print('PASS dense shared repack')
addon_utils.disable(m.__package__,default_set=True)
