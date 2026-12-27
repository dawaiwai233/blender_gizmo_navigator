# SPDX-License-Identifier: GPL-3.0-or-later
"""Scene-local switch and shareable, dedicated Walk collision collections."""
import bpy
from bpy.props import BoolProperty, EnumProperty, PointerProperty
from mathutils import Vector

from .navigation.placements import auxiliary

_TAG = "_gizmo_navigator_walk_rules"
_STATES = (
    ('INCLUDE', "Include", "Restrict Walk collisions to included objects and collections"),
    ('EXCLUDE', "Exclude", "Ignore these objects and collections, even if included elsewhere"),
)


def _invalidate(_owner=None, _context=None):
    from .navigation import spatial
    spatial._clear(reason="Collision links")


def _is_list(_owner, collection):
    return bool(collection.get(_TAG))


def _new(scene):
    rules = bpy.data.collections.new("Walk Collision")
    rules[_TAG] = True
    scene.gn_collision_links = rules
    return rules


def _assign(rules, targets, state, *, collections=False):
    members = rules.children if collections else rules.objects
    links = rules.collection_children if collections else rules.collection_objects
    # Link state lives on the relationship, not on the target datablock.
    existing = set(members)
    targets = dict.fromkeys(targets)
    if state == 'REMOVE':
        for target in targets:
            if target in existing:
                members.unlink(target)
    else:
        for target in targets:
            if target not in existing:
                members.link(target)
        for target, link in zip(members, links):
            if target in targets:
                link.light_linking.link_state = state
    _invalidate()


class Rules:
    """Resolve nested membership once per index. Exclusions always win."""
    def __init__(self, collection, hidden):
        self.hidden = hidden
        self.proxies = {}
        self.included = set()
        self.excluded = set()
        self.by_owner = set()
        self.owners_known = False
        self.placements = None
        self.dirty = False
        self.collections = {collection.session_uid}
        self.collections.update(child.session_uid for child in collection.children_recursive)
        self.only = False
        for members, links, nested in (
                (collection.objects, collection.collection_objects, False),
                (collection.children, collection.collection_children, True)):
            for target, link in zip(members, links):
                if link.light_linking.link_state == 'INCLUDE':
                    self.only = True
                    result = self.included
                else:
                    result = self.excluded
                if nested:
                    result.update(ob.session_uid for ob in target.all_objects if not auxiliary(ob))
                elif not auxiliary(target):
                    result.add(target.session_uid)

    def matches(self, other):
        return (other is not None and self.hidden == other.hidden and self.only == other.only and self.included == other.included
                and self.excluded == other.excluded and self.collections == other.collections)

    def allows(self, source, owner=None):
        return (source not in self.excluded and owner not in self.excluded and
                (not self.only or source in self.included or owner in self.included))

    def _accept(self, graph, result):
        source = result[4].original.session_uid
        if self.owners_known and source not in self.by_owner:
            return self.allows(source)
        # Build once per evaluation, not once per rejected surface.
        if self.placements is None:
            placements = set()
            paths = {}
            for item in graph.object_instances:
                uid = item.object.original.session_uid
                allowed = self.placement(item, uid, paths)
                if not self.owners_known and item.is_instance and allowed != self.allows(uid):
                    self.by_owner.add(uid)
                if allowed and (not self.owners_known or uid in self.by_owner) and item.show_self:
                    placements.add((uid, tuple(map(tuple, item.matrix_world))))
            self.placements = placements
            self.owners_known = True
            if source not in self.by_owner:
                return self.allows(source)
        return (source, tuple(map(tuple, result[5]))) in self.placements

    def placement(self, item, uid, paths):
        if not item.is_instance or not item.parent:
            return self.allows(uid)
        owner = item.parent.original.session_uid
        included = owner in self.included
        excluded = owner in self.excluded
        # Nested collection instances share the outermost parent. Their
        # persistent path carries the intervening instancer's suffix.
        if item.parent.instance_type == 'COLLECTION':
            path = tuple(i for i in item.persistent_id if i != 2147483647)
            included, excluded = paths.get((owner, path[1:]), (included, excluded))
            if item.object.instance_type == 'COLLECTION':
                paths[owner, path] = (included or uid in self.included, excluded or uid in self.excluded)
        return not excluded and uid not in self.excluded and (not self.only or included or uid in self.included)

    def ray_cast(self, scene, graph, origin, direction, distance):
        # Native queries cannot take an exclusion set. Walk through rejected
        # surfaces without hiding scene objects or extending the finite ray.
        start = Vector(origin)
        axis = Vector(direction).normalized()
        dominant = max(range(3), key=lambda i: abs(axis[i]))
        for _ in range(512):
            hit = scene.ray_cast(graph, start, axis, distance=distance)
            if not hit[0] or self._accept(graph, hit):
                return hit
            point = hit[1]
            eps = max(1e-6, abs(point[dominant]) * 2e-7)
            advance = max(0.0, (point - start).dot(axis)) + eps
            distance -= advance
            if distance <= 0:
                break
            start = point + axis * eps
        return False, None, None, -1, None, None


def active_rules(scene):
    collection = getattr(scene, 'gn_collision_links', None)
    if collection and scene.gn_use_collision_links:
        return Rules(collection, scene.gn_hidden_proxies)
    return None


class GN_OT_new_collision_links(bpy.types.Operator):
    bl_idname = "gizmo_navigator.new_collision_links"
    bl_label = "New Walk Collision Collection"
    bl_description = "Create a dedicated linking collection without changing the scene hierarchy"
    bl_options = {'UNDO'}

    def execute(self, context):
        _new(context.scene)
        return {'FINISHED'}


class GN_OT_link_collision(bpy.types.Operator):
    bl_idname = "gizmo_navigator.link_collision"
    bl_label = "Link to Walk Collision"
    bl_description = "Change direct Walk collision rules for selected objects and Outliner collections"
    bl_options = {'UNDO'}

    action: EnumProperty(name="Action", items=(*_STATES,
        ('REMOVE', "Remove", "Remove direct rules for the selection, keeping collection rules")))

    def execute(self, context):
        collections = []
        if context.area and context.area.type == 'OUTLINER':
            selected = getattr(context, "selected_ids", None) or ()
            objects = [item for item in selected if isinstance(item, bpy.types.Object)]
            collections = [item for item in selected if isinstance(item, bpy.types.Collection)
                           and not item.get(_TAG) and item != context.scene.collection]
        else:
            objects = list(context.selected_objects or ())
        if not objects and not collections:
            self.report({'WARNING'}, "Select objects or collections to link")
            return {'CANCELLED'}
        scene = context.scene
        rules = scene.gn_collision_links
        if not rules:
            if self.action == 'REMOVE':
                return {'CANCELLED'}
            rules = _new(scene)
        if not rules.is_editable:
            self.report({'WARNING'}, "The linking collection is read-only")
            return {'CANCELLED'}
        if objects:
            _assign(rules, objects, self.action)
        if collections:
            _assign(rules, collections, self.action, collections=True)
        return {'FINISHED'}


class GN_OT_link_collection(bpy.types.Operator):
    bl_idname = "gizmo_navigator.link_collision_collection"
    bl_label = "Link Collection to Walk Collision"
    bl_description = "Link a collection and all its descendants to Walk collision"
    bl_options = {'UNDO'}

    # A search popup avoids storing a datablock pointer on an operator.
    def _items(self, context):
        # RNA retains references to the strings while the popup is open.
        choices = [
            (str(col.session_uid), col.name, "", 'OUTLINER_COLLECTION', col.session_uid)
            for col in bpy.data.collections if not col.get(_TAG)]
        if getattr(type(self), "_choices", None) != choices:
            type(self)._choices = choices
        return type(self)._choices

    bl_property = "collection"
    collection: EnumProperty(name="Collection", items=_items)
    action: EnumProperty(name="Action", items=_STATES)

    def invoke(self, context, event):
        context.window_manager.invoke_search_popup(self)
        return {'RUNNING_MODAL'}

    def execute(self, context):
        rules = context.scene.gn_collision_links
        uid = self.collection
        col = next((item for item in bpy.data.collections if str(item.session_uid) == uid), None)
        if not rules or not rules.is_editable or not col or col.get(_TAG):
            return {'CANCELLED'}
        _assign(rules, (col,), self.action, collections=True)
        return {'FINISHED'}


class GN_MT_collision_add(bpy.types.Menu):
    bl_idname = "GN_MT_collision_add"
    bl_label = "Add Collision Links"

    def draw(self, context):
        layout = self.layout
        layout.operator_context = 'INVOKE_DEFAULT'
        for action, label in (('INCLUDE', "Include Selected"), ('EXCLUDE', "Exclude Selected")):
            layout.operator(GN_OT_link_collision.bl_idname, text=label, icon='OBJECT_DATA').action = action
        layout.separator()
        for action, label in (('INCLUDE', "Include Collection..."), ('EXCLUDE', "Exclude Collection...")):
            layout.operator(GN_OT_link_collection.bl_idname, text=label, icon='OUTLINER_COLLECTION').action = action


class SCENE_PT_gn_collision(bpy.types.Panel):
    bl_label = "Gizmo Navigator"
    bl_space_type = 'PROPERTIES'
    bl_region_type = 'WINDOW'
    bl_context = 'scene'
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        scene = context.scene
        header, body = self.layout.panel("gn_collision_links_panel")
        header.prop(scene, "gn_use_collision_links", text="Collision Linking")
        if body is None:
            return
        body.active = scene.gn_use_collision_links
        body.template_ID(scene, "gn_collision_links", new=GN_OT_new_collision_links.bl_idname)
        rules = scene.gn_collision_links
        if not rules:
            return
        row = body.row()
        row.enabled = rules.is_editable
        row.column().template_light_linking_collection(row, scene, "gn_collision_links")
        buttons = row.column(align=True)
        buttons.menu(GN_MT_collision_add.bl_idname, text="", icon='ADD')
        buttons.operator("object.light_linking_unlink_from_collection", text="", icon='REMOVE')
        body.prop(scene, "gn_hidden_proxies")


def _menu(self, context):
    if context.mode == 'OBJECT' or (context.area and context.area.type == 'OUTLINER'):
        self.layout.separator()
        self.layout.operator_menu_enum(GN_OT_link_collision.bl_idname, "action")


_classes = (GN_OT_new_collision_links, GN_OT_link_collision, GN_OT_link_collection,
            GN_MT_collision_add, SCENE_PT_gn_collision)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.gn_collision_links = PointerProperty(
        name="Walk Collision", type=bpy.types.Collection, poll=_is_list, update=_invalidate,
        description="Dedicated collision list shared by scenes that use this collection")
    bpy.types.Scene.gn_use_collision_links = BoolProperty(
        name="Collision Linking", default=True, update=_invalidate, options=set(),
        description="Use this scene's Walk collision list. Disable to temporarily ignore all rules")
    bpy.types.Scene.gn_hidden_proxies = BoolProperty(
        name="Include Hidden Proxies", default=False, update=_invalidate, options=set(),
        description="Also collide with hidden meshes explicitly included here or through a collection. "
                    "Only evaluated meshes in this scene are eligible")
    bpy.types.VIEW3D_MT_make_links.append(_menu)
    bpy.types.OUTLINER_MT_collection.append(_menu)
    bpy.types.OUTLINER_MT_object.append(_menu)


def unregister():
    bpy.types.OUTLINER_MT_object.remove(_menu)
    bpy.types.OUTLINER_MT_collection.remove(_menu)
    bpy.types.VIEW3D_MT_make_links.remove(_menu)
    del bpy.types.Scene.gn_hidden_proxies
    del bpy.types.Scene.gn_use_collision_links
    del bpy.types.Scene.gn_collision_links
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
