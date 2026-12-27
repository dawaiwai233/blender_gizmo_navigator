"""Identity and cache regressions. Run in a disposable factory scene."""
import bpy, addon_utils
from mathutils import Vector
from unittest.mock import patch
m = addon_utils.enable("bl_ext.user_default.gizmo_navigator",default_set=True)
sp=m.spatial
c=bpy.context
p=c.preferences.addons[m.__package__].preferences
l,s=c.view_layer,c.scene
cube=c.object
col=cube.users_collection[0]
r=sp.WalkRays(c)

def make(x,y=0):
    ob=cube.copy()
    ob.data=cube.data.copy()
    ob.location=(x,y,0)
    col.objects.link(ob)
    return ob

def remove(ob):
    bpy.data.objects.remove(ob,do_unlink=True)

def check(x,y=0,hit=True):
    l.update()
    v=((x,y,4),(0,0,-1),12)
    a=r(*v)
    b=s.ray_cast(l.depsgraph,*v[:2],distance=v[2])
    assert sp._index is idx and not idx.retry_after, (r.index_event,idx.retry_reason,x,y)
    assert a[0]==hit==b[0] and len(a)==3, (x,y,hit,a,b,r.index_event)
    if hit: assert abs(a[1].z-b[1].z)<1e-5
    return r.index_event

def verify():
    fresh=sp._Index(s.as_pointer(),l.depsgraph)
    assert idx.changes.placements==fresh.changes.placements
    assert idx.changes.direct.keys()==fresh.changes.direct.keys()
    assert idx.counts==fresh.counts
    assert all(uid in idx.changes.direct for uid in idx.dynamic.boxes)
    assert all(uid in idx.changes.direct for uid in idx.changes.grouped)
    assert idx.dynamic.entries==sum(box[-1] for box in idx.dynamic.footprints.values())

slats=[make(10,i*.05) for i in range(8)]
for o in slats:o.scale.y=.01
l.update()
idx=r._current(l.depsgraph)
assert idx.grid.groups==1
check(10)
check(0)
uid=slats[0].session_uid
g=idx.changes.grouped[uid][-1]
assert g in idx.cache.trees
for o in slats[:3]:remove(o)
check(10,hit=False)
check(10,.15)
assert idx.grid.groups==0 and not idx.cache.trees
verify()
with patch.object(idx.grid, 'column', side_effect=AssertionError("unneeded prefetch")):
    r.prefetch(10,0,0,1.6,Vector((1,0,0)))
# Hide and restore as dynamic, including two overlapping objects.
a,b=make(22),make(22)
check(22)
a.hide_set(True)
b.hide_set(True)
check(22,hit=False)
b.hide_set(False)
check(22)
a.hide_set(False)
check(22)
verify()
removed=(a.session_uid,b.session_uid)
for ob in (a,b):remove(ob)
assert check(22,hit=False)==("Incremental","Removed")
for uid in removed:
    for mapping in (idx.dynamic.boxes,idx.dynamic.local,idx.dynamic.footprints,idx.transforms,idx.changes.direct):
        assert uid not in mapping
verify()
# Multiple graph callbacks and a same-name replacement before the next query.
o=make(33)
check(33)
o.location.x=36
l.update()
name=o.name
remove(o)
q=make(44)
q.name=name
assert check(44)==("Incremental","Scene members")
check(33,hit=False)
check(36,hit=False)
verify()
# Hidden object deleted without being restored, then add a replacement.
q.hide_set(True)
check(44,hit=False)
remove(q)
q=make(-10)
check(-10)
check(44,hit=False)
verify()
# Linked membership with a stable set of collision rules.
rules=m.linking._new(s)
m.linking._assign(rules,[cube],'EXCLUDE')
l.update()
idx=r._current(l.depsgraph)
check(-10)
q.hide_set(True)
check(-10,hit=False)
verify()
q.hide_set(False)
check(-10)
verify()
remove(q)
check(-10,hit=False)
verify()
print("PASS static and dynamic deletion, dense split, prefetch gate, hide, replacement, links")
addon_utils.disable(m.__package__,default_set=True)
