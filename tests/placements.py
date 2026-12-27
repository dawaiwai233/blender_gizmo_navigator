"""Run on a factory scene in an isolated extension repository."""
import bpy, addon_utils
c=bpy.context
s,l=c.scene,c.view_layer
cube=c.object
m=addon_utils.enable('bl_ext.user_default.gizmo_navigator',default_set=True)
sp=m.spatial
r=sp.WalkRays(c)
bpy.ops.object.text_add(location=(10,0,0))
font=c.object
font.data.body='T'
bpy.ops.curve.primitive_bezier_curve_add(location=(20,0,0))
curve=c.object
curve.data.bevel_depth=.2
bpy.ops.object.metaball_add(location=(30,0,0))
ball=c.object
col=bpy.data.collections.new('Boxes')
child=bpy.data.objects.new('Child',cube.data.copy())
col.objects.link(child)
for i in [40,50]:
    root=bpy.data.objects.new('Root',None)
    root.instance_type='COLLECTION'
    root.instance_collection=col
    root.location.x=i
    s.collection.objects.link(root)
l.update()
idx=r._current(l.depsgraph)
def verify(name):
    l.update()
    for x in (0,10,20,30,40,50):
        for offset in (0,1,2,3,4,5,6):
            for u,v in [(.1,.05),(.27,.5)]:
                pos=(x+offset+u,v,12)
                a=r(pos,(0,0,-1),30)
                b=s.ray_cast(l.depsgraph,pos,(0,0,-1),distance=30)
                assert a[0]==b[0] and (not b[0] or (a[1]-b[1]).length<1e-4),(name,pos,a,b)
    print(name,r.index_event)
    assert sp._index is idx and not idx.retry_after,(idx.retry_reason,idx.changes.placed.keys())
verify("Start")
for obj in (font,curve,ball,root,child):
    obj.location.x+=3
    verify(obj.name)
root.scale=(1,1,-2)
verify('scale')
font.data.body='TEE'
verify('text')
ball.data.elements[0].radius=3
verify('ball')
curve.data.bevel_depth=.5
verify('curve')
for v in child.data.vertices:v.co.z*=2
child.data.update()
verify('source mesh')
walk=m.gravity.Walk(c,c.preferences.addons[m.__package__].preferences)
walk.toggle(0,0,2.6,feedback=False)
def notify():
    cube.location.z+=1
    l.update()
idx.idle_since-=61
idx.upkeep=idx.build_cost
notify()
assert sp._index is idx and walk in sp._walkers
walk.toggle(0,0,2.6)
assert not sp._walkers and idx.upkeep==0
idx.upkeep=idx.build_cost
notify()
assert sp._index is idx
idx.idle_since-=61
notify()
assert sp._index is None
walk.toggle(0,0,4.6,feedback=False)
assert sp._index is not idx and walk.probe.cast.index_event==("Rebuilt","Wake")
print("PASS Active/Standby/Sleeping and placements")
addon_utils.disable(m.__package__,default_set=True)
