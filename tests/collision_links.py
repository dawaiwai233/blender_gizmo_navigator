import bpy
c=bpy.context
o=c.object
def link(empty,col,x,dest=None):
    ob=bpy.data.objects.new(empty,None)
    ob.instance_type='COLLECTION'
    ob.instance_collection=col
    ob.location.x=x
    (dest or c.scene.collection).objects.link(ob)
    return ob
col=bpy.data.collections.new('Source')
col.objects.link(o)
nested=bpy.data.collections.new('Nested')
internal=link('inner',col,2,nested)
link('outer',nested,5)
link('direct',col,10)
host=bpy.data.objects.new('GN',bpy.data.meshes.new('GN'))
c.scene.collection.objects.link(host)
tree=bpy.data.node_groups.new('GN','GeometryNodeTree')
tree.interface.new_socket(name='Geometry',in_out='OUTPUT',socket_type='NodeSocketGeometry')
info=tree.nodes.new('GeometryNodeMeshCube')
ins=tree.nodes.new('GeometryNodeGeometryToInstance')
out=tree.nodes.new('NodeGroupOutput')
tree.links.new(info.outputs[0],ins.inputs[0])
tree.links.new(ins.outputs[0],out.inputs['Geometry'])
modif=host.modifiers.new('GN','NODES')
modif.node_group=tree
host.location.x=15
c.view_layer.update()
g=c.view_layer.depsgraph
import addon_utils
m=addon_utils.enable('bl_ext.user_default.gizmo_navigator',default_set=True)
r=m.spatial.WalkRays(c)
rules=m.linking._new(c.scene)
def check(positions):
    c.view_layer.update()
    for x in [0,7,10,15]:
        ray=((x,0,5),(0,0,-1),10)
        a=r(*ray)
        b=r._native(c.view_layer.depsgraph,*ray)
        assert a[0]==b[0]==(x in positions),(x,a,b,positions,r.collider_counts)
        if a[0]:
            assert len(a)==3 and abs(a[1].z-b[1].z)<1e-5,(x,a,b)
    print('PASS',positions,r.collider_counts)
check([0,7,10,15])
m.linking._assign(rules,[internal],'EXCLUDE')
check([0,10,15])
m.linking._assign(rules,[internal],'INCLUDE')
check([7])
m.linking._assign(rules,[c.scene.objects['outer']],'EXCLUDE')
check([])
m.linking._assign(rules,[host,c.scene.objects['direct']],'INCLUDE')
check([10,15])
m.linking._assign(rules,[o],'EXCLUDE')
check([15])
addon_utils.disable(m.__package__,default_set=True)
