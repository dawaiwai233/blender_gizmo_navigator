# SPDX-License-Identifier: GPL-3.0-or-later
import bpy

from . import debug_view, overlay
from .keymap import Bindings, SHORTCUTS
from .navigation.pan import _Dolly
from .navigation.rotate import _Look, _MOVE_KEYS
from .navigation.spatial import walk_active
from .navigation.zoom import _Lens, _LENS_KEYS
from .statusbar import _status_draw


def _highlighted_mode(context):
    group = context.gizmo_group
    if group is not None and group.bl_idname == 'VIEW3D_GGT_navigate':
        for gizmo in group.gizmos:
            if gizmo.is_highlight:
                if gizmo.bl_idname == 'VIEW3D_GT_navigate_rotate':
                    return 'LOOK'
                return {'VIEW_PAN': 'DOLLY', 'VIEW_ZOOM': 'LENS'}.get(getattr(gizmo, 'icon', None))
    return None


_GESTURES = {'DOLLY': _Dolly, 'LOOK': _Look, 'LENS': _Lens}


class _NavigationDrag:
    @classmethod
    def poll(cls, context):
        return (context.area is not None and context.area.type == 'VIEW_3D'
                and context.region_data is not None
                and (context.region_data.view_perspective == 'CAMERA') == cls.camera_view
                and _highlighted_mode(context) is not None)

    def invoke(self, context, event):
        space = context.space_data
        direct_mode = getattr(self, 'direct_mode', '')
        mode = direct_mode or _highlighted_mode(context)
        if mode is None:
            return {'PASS_THROUGH'}
        cam = space.camera if self.camera_view else None
        if self.camera_view and (not cam or cam.type != 'CAMERA'):
            self.report({'WARNING'}, "No active camera")
            return {'CANCELLED'}
        if mode != 'LENS':
            if cam and (not cam.is_editable or any(not c.mute and c.influence and c.is_valid
                                                    for c in cam.constraints)):
                self.report({'WARNING'}, "Camera is read-only or has active constraints")
                return {'CANCELLED'}
            if not cam and (space.lock_object or space.lock_cursor):
                self.report({'WARNING'}, "Unlock the view before navigating")
                return {'CANCELLED'}
        addon = context.preferences.addons.get(__package__)
        prefs = addon.preferences if addon else None
        try:
            self.gesture = _GESTURES[mode](context, cam, prefs)
        except ValueError as exc:
            self.report({'WARNING'}, str(exc))
            return {'CANCELLED'}
        self.mode = mode
        self.keys = self.gesture.keys = Bindings(prefs)
        self.keys.begin(event, bool(direct_mode), getattr(self, 'release_key', ''))
        right_drag = direct_mode and self.properties.is_property_set("drag_origin")
        if right_drag:
            # Modifiers held now were pressed after the bare right press.
            self.keys.blocked_mods.clear()
        self.trigger = None if self.keys.direct else self.keys.trigger
        self.confirm_button = self.keys.confirm_key(mode)
        self.cancel_button = self.keys.cancel_key(mode)
        self.crosshair = None
        self.debug_handle = None
        if mode == 'DOLLY':
            style = prefs.pan_crosshair if prefs else 'WALK'
            self.crosshair = overlay.show_crosshair(context.region, cam, style, prefs, self.gesture)
        elif mode == 'LOOK':
            style = prefs.rotate_crosshair if prefs else 'WALK'
            if self.gesture.walk.probe.debug:
                self.debug_handle = debug_view.show(context.region, self.gesture.walk)
            self.crosshair = overlay.show_crosshair(context.region, cam, style, prefs)
            self.gesture.sync_timer(context)
            self.gesture.set_speed_modifier(event)
            self.gesture.update_header(context)
        elif self.gesture.warning:
            self.report({'WARNING'}, self.gesture.warning)
        self.changed = mode == 'LOOK' and any(self.gesture.offset_world)
        self.anchor = self.last = (event.mouse_x, event.mouse_y)
        if direct_mode and (right_drag or event.value == 'CLICK_DRAG' or getattr(self, 'from_drag', False)):
            # Include the displacement that crossed the threshold, even if
            # release is the very next event. Warp back to the press position.
            if right_drag:
                self.anchor = tuple(self.drag_origin)
            else:
                self.anchor = (event.mouse_prev_press_x, event.mouse_prev_press_y)
            self._move(context, event, *self.anchor)
        context.window_manager.modal_handler_add(self)
        context.workspace.status_text_set(_status_draw(context.window, mode, self.gesture))
        context.window.cursor_modal_set('NONE')
        return {'RUNNING_MODAL'}

    def _finish(self, context, warp=True):
        overlay.remove(self.debug_handle)
        overlay.remove(self.crosshair)
        if self.mode == 'LOOK':
            walk_active(self.gesture.walk, False)
            self.gesture.stop_timer(context)
            self.gesture.sprint_view.restore()
        else:
            self.gesture.close()
        if context.region:
            context.region.tag_redraw()
        context.workspace.status_text_set(None)
        if context.area and self.mode in {'LENS', 'LOOK'}:
            context.area.header_text_set(None)
        if context.window:
            try:
                if warp and self.anchor != self.last:
                    context.window.cursor_warp(*self.anchor)
            finally:
                context.window.cursor_modal_restore()

    def cancel(self, context):
        self._cancel(context, False)

    def _cancel(self, context, warp):
        try:
            self.gesture.restore()
            if context.region:
                context.region.tag_redraw()
        finally:
            self._finish(context, warp)

    def _move(self, context, event, x, y):
        dx, dy = event.mouse_x - x, event.mouse_y - y
        self.last = (event.mouse_x, event.mouse_y)
        if dy or dx:
            changed = self.gesture.move(context, event, dx, dy)
            if changed is None:  # Moving look will publish on the navigation tick.
                return
            self.changed = changed
            if self.mode == 'LOOK':
                self.gesture.update_header(context)
            context.region.tag_redraw()

    def modal(self, context, event):
        if event.type in {'ESC', 'WINDOW_DEACTIVATE'} or (
                event.type == self.cancel_button and event.value == 'PRESS'):
            self._cancel(context, event.type != 'WINDOW_DEACTIVATE')
            return {'CANCELLED'}
        keys = self.keys
        if not keys.update(event):
            return {'RUNNING_MODAL'}
        if keys.direct:
            confirm = event.value == 'PRESS' and event.type in {self.confirm_button, 'RET', 'NUMPAD_ENTER'}
        else:
            confirm = event.type == self.trigger and event.value == 'RELEASE'
        if self.mode == 'LENS' and event.type in {'RET', 'NUMPAD_ENTER'} and event.value == 'PRESS':
            confirm = True
        if confirm:
            if self.mode == 'LENS':
                self.gesture.confirm()
            if self.mode == 'LOOK':
                if self.gesture.advance(context):
                    self.changed = True
                if not self.gesture.locked:
                    self.gesture.confirm()
            # During comparison the displayed lens is already the original.
            preview = self.mode == 'LENS' and self.gesture.preview is not None
            self._finish(context)
            return {'FINISHED'} if self.changed and not preview else {'CANCELLED'}
        if self.mode == 'LOOK':
            look = self.gesture
            move_key = keys.moves.get(event.type)
            if event.type == 'TIMER' and not look.timer_ready():
                return {'PASS_THROUGH'}
            # Finish the previous interval before changing input modes.
            if event.type == 'TIMER' or (event.value in {'PRESS', 'RELEASE'} and not event.is_repeat):
                if look.advance(context):
                    self.changed = True
                    look.update_header(context)
                    context.region.tag_redraw()
                elif self.debug_handle and look.walk.enabled:
                    # The contact changed even if the wall stopped all motion.
                    context.region.tag_redraw()
            if event.type == 'TIMER':
                return {'PASS_THROUGH'}
            previous_speed = look.walk_speed
            navigation_key = move_key is not None
            action = event.type in {keys.gravity, keys.jump, keys.height_reset, keys.collision}
            if (navigation_key or action) and not event.is_repeat and event.value in {'PRESS', 'RELEASE'}:
                if (action or move_key in _MOVE_KEYS) and look.locked:
                    if event.value == 'PRESS':
                        self.report({'WARNING'}, "Camera location is locked")
                elif action:
                    if event.value == 'RELEASE' and event.type == keys.jump:
                        look.release_jump(context)
                    if event.value == 'PRESS':
                        look.action(context, event.type)
                        self.changed |= any(look.offset_world)
                        look.update_header(context)
                        context.region.tag_redraw()
                else:
                    look.input(context, event, move_key)
            look.set_speed_modifier(event)
            roll_key = event.type == keys.roll
            if roll_key and not event.is_repeat:
                look.set_roll(event.value == 'PRESS')
            if action or roll_key or look.walk_speed != previous_speed:
                context.workspace.status_text_set(_status_draw(context.window, 'LOOK', look))
            if roll_key:
                look.update_header(context)
            if event.type == keys.correct:
                if event.value == 'PRESS' and not event.is_repeat and look.correct_z():
                    self.changed = True
                    if look.rolling:
                        look.move(context, event, 0, 0)
                    look.update_header(context)
                    context.region.tag_redraw()
                return {'RUNNING_MODAL'}
            if look.rolling and event.value in {'PRESS', 'RELEASE'} and event.type != self.trigger:
                self.changed = look.move(context, event, 0, 0)
                look.update_header(context)
                context.region.tag_redraw()
            if navigation_key or action or roll_key:
                return {'RUNNING_MODAL'}
        if self.mode == 'DOLLY' and event.type == keys.orbit and event.type != self.trigger:
            if not event.is_repeat and event.value in {'PRESS', 'RELEASE'}:
                try:
                    self.gesture.set_orbit(context, event.value == 'PRESS')
                    context.workspace.status_text_set(_status_draw(context.window, 'DOLLY', self.gesture))
                except ValueError as exc:
                    self.report({'WARNING'}, str(exc))
                self.last = (event.mouse_x, event.mouse_y)
                context.region.tag_redraw()
            return {'RUNNING_MODAL'}
        if self.mode == 'LENS':
            lens = self.gesture
            if event.type in {keys.zoom_mode, keys.zoom_target, keys.compare}:
                if not event.is_repeat and event.value in {'PRESS', 'RELEASE'}:
                    pressed = event.value == 'PRESS'
                    try:
                        if event.type == keys.compare:
                            lens.compare(context, pressed)
                        elif event.type == keys.zoom_mode:
                            lens.switch(context, pressed)
                        elif pressed:
                            lens.cycle_target(context)
                    except ValueError as exc:
                        self.report({'WARNING'}, str(exc))
                    context.workspace.status_text_set(_status_draw(context.window, 'LENS', lens))
                    self.last = (event.mouse_x, event.mouse_y)
                    context.region.tag_redraw()
                return {'RUNNING_MODAL'}
            if lens.preview is not None:
                if event.type == 'MOUSEMOVE':
                    self.last = (event.mouse_x, event.mouse_y)
                return {'RUNNING_MODAL'}
            if event.value == 'PRESS' and (event.type in _LENS_KEYS or event.type in {keys.reset, 'BACK_SPACE'}):
                if event.type == 'BACK_SPACE' and not lens.typed and keys.reset != 'BACK_SPACE':
                    return {'RUNNING_MODAL'}
                if event.type == keys.reset and (event.is_repeat and not lens.typed or
                                                lens.typed and event.type != 'BACK_SPACE'):
                    return {'RUNNING_MODAL'}
                was_typing = bool(lens.typed)
                self.changed = lens.type_value(context, event.type)
                if was_typing != bool(lens.typed):
                    context.workspace.status_text_set(_status_draw(context.window, 'LENS', lens))
                context.region.tag_redraw()
                return {'RUNNING_MODAL'}
        if event.type == 'MOUSEMOVE':
            self._move(context, event, *self.last)
        return {'RUNNING_MODAL'}


# Only camera edits belong in Blender's undo history.
class VIEW3D_OT_gizmo_navigator(_NavigationDrag, bpy.types.Operator):
    bl_idname = "view3d.gizmo_navigator"
    bl_label = "Gizmo Navigator"
    bl_options = {'INTERNAL', 'BLOCKING', 'GRAB_CURSOR'}
    camera_view = False


class VIEW3D_OT_gizmo_navigator_camera(_NavigationDrag, bpy.types.Operator):
    bl_idname = "view3d.gizmo_navigator_camera"
    bl_label = "Gizmo Navigator Camera"
    bl_options = {'INTERNAL', 'BLOCKING', 'GRAB_CURSOR', 'UNDO'}
    camera_view = True


# Keep direct launchers independent of the highlighted gizmo. Camera changes
# run in a separate UNDO operator, just as they do for gizmo drags.
class VIEW3D_OT_gizmo_navigator_direct_camera(_NavigationDrag, bpy.types.Operator):
    bl_idname = "view3d.gizmo_navigator_direct_camera"
    bl_label = "Gizmo Navigator Camera"
    bl_options = {'INTERNAL', 'BLOCKING', 'GRAB_CURSOR', 'UNDO'}
    camera_view = True
    # Nested INVOKE_DEFAULT receives the window's PRESS instead of CLICK_DRAG.
    from_drag: bpy.props.BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})
    drag_origin: bpy.props.IntVectorProperty(size=2, options={'HIDDEN', 'SKIP_SAVE'})
    direct_mode: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    release_key: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})

    @classmethod
    def poll(cls, context):
        return (context.area is not None and context.area.type == 'VIEW_3D' and context.region_data is not None
                and context.region_data.view_perspective == 'CAMERA')


class _DirectNavigation(_NavigationDrag):
    drag_origin: bpy.props.IntVectorProperty(size=2, options={'HIDDEN', 'SKIP_SAVE'})
    release_key: bpy.props.StringProperty(options={'HIDDEN', 'SKIP_SAVE'})
    bl_options = {'BLOCKING', 'GRAB_CURSOR'}
    camera_view = False

    @classmethod
    def poll(cls, context):
        return (context.area is not None and context.area.type == 'VIEW_3D'
                and context.region_data is not None)

    def invoke(self, context, event):
        if context.region_data.view_perspective == 'CAMERA':
            drag = {'drag_origin': tuple(self.drag_origin)} if self.properties.is_property_set("drag_origin") else {}
            result = bpy.ops.view3d.gizmo_navigator_direct_camera(
                'INVOKE_DEFAULT', direct_mode=self.direct_mode, release_key=self.release_key,
                from_drag=event.value == 'CLICK_DRAG', **drag)
            return {'FINISHED'} if 'RUNNING_MODAL' in result else {'CANCELLED'}
        return super().invoke(context, event)


class VIEW3D_OT_gizmo_navigator_rotate(_DirectNavigation, bpy.types.Operator):
    bl_idname = SHORTCUTS['start_rotate']
    bl_label = "Gizmo Navigator – Rotate View"
    bl_description = "Look around, roll, walk or fly"
    direct_mode = 'LOOK'


class VIEW3D_OT_gizmo_navigator_zoom(_DirectNavigation, bpy.types.Operator):
    bl_idname = SHORTCUTS['start_zoom']
    bl_label = "Gizmo Navigator – Zoom View"
    bl_description = "Adjust focal length"
    direct_mode = 'LENS'


class VIEW3D_OT_gizmo_navigator_pan(_DirectNavigation, bpy.types.Operator):
    bl_idname = SHORTCUTS['start_pan']
    bl_label = "Gizmo Navigator – Pan View"
    bl_description = "Dolly, pan and orbit"
    direct_mode = 'DOLLY'


direct_classes = (VIEW3D_OT_gizmo_navigator_direct_camera, VIEW3D_OT_gizmo_navigator_rotate,
                  VIEW3D_OT_gizmo_navigator_zoom, VIEW3D_OT_gizmo_navigator_pan)


def draw_navigation(self, context):
    layout = self.layout
    layout.separator()
    layout.operator_context = 'INVOKE_REGION_WIN'
    for operator, icon in zip(SHORTCUTS.values(), ('ORIENTATION_GIMBAL', 'VIEW_ZOOM', 'VIEW_PAN')):
        layout.operator(operator, icon=icon)
