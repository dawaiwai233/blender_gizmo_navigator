# SPDX-License-Identifier: GPL-3.0-or-later
"""Defer a 3D View context menu only while a bare right drag is assigned."""
import bpy
from bpy.props import StringProperty


# Mode keymaps handle PRESS before the generic 3D View sees a drag. The same
# keymaps can be active in other editors, so also restrict the operator's poll.
MODE_MAPS = (
    'Object Mode', 'Mesh', 'Curve', 'Curves', 'Armature', 'Pose', 'Metaball',
    'Lattice', 'Font', 'Particle', 'Sculpt', 'Image Paint', 'Vertex Paint',
    'Weight Paint', 'Grease Pencil Edit Mode', 'Grease Pencil Draw Mode',
    'Grease Pencil Sculpt Mode', 'Grease Pencil Vertex Paint',
    'Grease Pencil Weight Paint',
)


def _right_items(km):
    if km:
        for item in km.keymap_items:
            if (item.active and item.type == 'RIGHTMOUSE' and item.key_modifier == 'NONE'
                    and (item.any or not (item.ctrl or item.shift or item.alt or item.oskey))):
                yield item


def _popup(context, keymap):
    configs = context.window_manager.keyconfigs
    if getattr(configs.active.preferences, 'select_mouse', None) == 'RIGHT':
        return None
    maps = configs.user.keymaps
    if any(any(_right_items(maps.get(name))) for name in ('3D View', '3D View Generic', 'Object Non-modal')):
        return None
    target = None
    for item in _right_items(maps.get(keymap)):
        if item.idname == VIEW3D_OT_gizmo_navigator_right.bl_idname:
            continue
        if item.idname == 'brush.stencil_control':
            if bpy.ops.brush.stencil_control.poll():
                return None
            continue
        if item.idname == 'paint.grab_clone':
            if bpy.ops.paint.grab_clone.poll():
                return None
            continue
        if (target or item.idname not in {'wm.call_menu', 'wm.call_panel'}
                or item.value != 'PRESS' or item.any):
            return None
        name = item.properties.name
        if not (name.startswith('VIEW3D_') and name.endswith('_context_menu')):
            return None
        target = (item.idname, name, getattr(item.properties, 'keep_open', False))
    return target


class VIEW3D_OT_gizmo_navigator_right(bpy.types.Operator):
    bl_idname = "view3d.gizmo_navigator_right"
    bl_label = "Gizmo Navigator – Right Drag"
    bl_options = {'INTERNAL'}

    keymap: StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return (context.area is not None and context.area.type == 'VIEW_3D'
                and context.region is not None and context.region.type == 'WINDOW'
                and context.region_data is not None and context.gizmo_group is None)

    def invoke(self, context, event):
        from .keymap import SHORTCUTS, _preferences, _right_action
        prefs = _preferences(context)
        action = _right_action(prefs) if prefs else None
        if not action or event.type != 'RIGHTMOUSE' or event.value != 'PRESS':
            return {'PASS_THROUGH'}
        self.launcher = SHORTCUTS[action].split('.')[1]
        self.popup = _popup(context, self.keymap)
        if self.popup is None:
            return {'PASS_THROUGH'}
        self.origin = event.mouse_x, event.mouse_y
        prefs = context.preferences
        inputs = prefs.inputs
        pixels = inputs.drag_threshold_tablet if event.is_tablet else inputs.drag_threshold_mouse
        self.threshold = int(pixels * prefs.system.ui_scale)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        if event.type in {'ESC', 'WINDOW_DEACTIVATE'} or not self.poll(context):
            return {'CANCELLED'}
        if event.type == 'RIGHTMOUSE' and event.value == 'RELEASE':
            operator, name, keep_open = self.popup
            if operator == 'wm.call_panel':
                bpy.ops.wm.call_panel('INVOKE_DEFAULT', name=name, keep_open=keep_open)
            else:
                bpy.ops.wm.call_menu('INVOKE_DEFAULT', name=name)
            return {'FINISHED'}
        if event.type == 'MOUSEMOVE':
            x, y = self.origin
            if max(abs(event.mouse_x - x), abs(event.mouse_y - y)) > self.threshold:
                start = getattr(bpy.ops.view3d, self.launcher)
                result = start('INVOKE_DEFAULT', release_key='RIGHTMOUSE', drag_origin=self.origin)
                return {'FINISHED'} if 'RUNNING_MODAL' in result or 'FINISHED' in result else {'CANCELLED'}
        if event.type.startswith('TIMER'):
            return {'PASS_THROUGH'}
        return {'RUNNING_MODAL'}
