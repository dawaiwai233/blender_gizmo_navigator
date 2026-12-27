# SPDX-License-Identifier: GPL-3.0-or-later
"""Preserve navigation gizmos once on entry to Blender's Focus Mode."""
import bpy
from bpy.app.handlers import persistent


SUPPORTED = bpy.app.version >= (5, 0, 0)
_handle = None
_visible = set()
_pending = set()


def _restore():
    # Writing RNA inside a draw callback is unsafe. Resolve the live space
    # again in case the window closed or the user already left Focus Mode.
    requests = _pending.copy()
    _pending.clear()
    for window in bpy.context.window_manager.windows:
        screen = window.screen
        if not screen or not screen.show_fullscreen:
            continue
        for area in screen.areas:
            if area.type != 'VIEW_3D':
                continue
            space = area.spaces.active
            if ((window.as_pointer(), space.as_pointer()) in requests
                    and not space.show_region_header and not space.show_gizmo_navigate):
                space.show_gizmo_navigate = True
                area.tag_redraw()


def _observe():
    # Blender switches screens without publishing an RNA change. The same
    # SpaceView3D moves into the temporary screen, so track it by identity.
    context = bpy.context
    space = context.space_data
    key = (context.window.as_pointer(), space.as_pointer())
    if not context.screen.show_fullscreen:
        if space.show_gizmo_navigate:
            _visible.add(key)
        else:
            _visible.discard(key)
        return
    if key not in _visible:
        return
    # Consume the transition even for ordinary maximization. Never enforce
    # visibility on subsequent redraws, including after a manual toggle.
    _visible.discard(key)
    if not space.show_region_header and not space.show_gizmo_navigate:
        _pending.add(key)
        if not bpy.app.timers.is_registered(_restore):
            bpy.app.timers.register(_restore)


@persistent
def _clear(_dummy=None):
    _visible.clear()
    _pending.clear()
    if bpy.app.timers.is_registered(_restore):
        bpy.app.timers.unregister(_restore)


def update(prefs, context):
    global _handle
    if not SUPPORTED or bpy.app.background:
        return
    if not prefs.keep_navigation_gizmos:
        unregister()
    elif _handle is None:
        _handle = bpy.types.SpaceView3D.draw_handler_add(_observe, (), 'WINDOW', 'POST_PIXEL')
        bpy.app.handlers.load_pre.append(_clear)
        # Registering the draw handler itself does not request a redraw.
        for window in context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == 'VIEW_3D':
                    area.tag_redraw()


def register():
    if SUPPORTED and not bpy.app.background:
        addon = bpy.context.preferences.addons.get(__package__)
        if addon:
            update(addon.preferences, bpy.context)


def unregister():
    global _handle
    if _handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_handle, 'WINDOW')
        _handle = None
    if _clear in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(_clear)
    _clear()
