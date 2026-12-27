# SPDX-License-Identifier: GPL-3.0-or-later
import bpy

from . import focus, keymap, linking, overlay
from .navigation import gravity, spatial, zoom
from .operators import (VIEW3D_OT_gizmo_navigator, VIEW3D_OT_gizmo_navigator_camera,
                        direct_classes, draw_navigation)
from .preferences import (GizmoNavigatorPreferences, GN_OT_restore_settings, update_debug,
                          GN_OT_copy_statistics, GN_OT_reset_statistics)


_classes = (GizmoNavigatorPreferences, GN_OT_restore_settings,
            GN_OT_copy_statistics, GN_OT_reset_statistics,
            keymap.GN_OT_record_key, keymap.GN_OT_clear_key, keymap.GN_OT_reset_key,
            keymap.VIEW3D_OT_gizmo_navigator_right,
            VIEW3D_OT_gizmo_navigator, VIEW3D_OT_gizmo_navigator_camera, *direct_classes)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)
    bpy.types.VIEW3D_MT_view_navigation.append(draw_navigation)
    addon = bpy.context.preferences.addons.get(__package__)
    if addon:
        prefs = addon.preferences
        update_debug(prefs, bpy.context)
        if not prefs.is_property_set("marker_color"):
            for old in ("orbit_center_color", "zoom_target_color"):
                if prefs.is_property_set(old):
                    prefs.marker_color = tuple(getattr(prefs, old))
                    break
    keymap.register()
    linking.register()
    spatial.register()
    focus.register()


def unregister():
    spatial.unregister()
    linking.unregister()
    zoom._SESSION.clear()
    gravity._SESSION.clear()
    focus.unregister()
    overlay.unregister()
    keymap.unregister()
    bpy.types.VIEW3D_MT_view_navigation.remove(draw_navigation)
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
