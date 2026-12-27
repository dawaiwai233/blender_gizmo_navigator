# SPDX-License-Identifier: GPL-3.0-or-later
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty

from . import focus, keymap
from .navigation.gravity import DEFAULT_STEP_HEIGHT
from .navigation.metrics import stats
from .translations import iface
from .overlay import DEFAULT_CENTER_COLOR
from .navigation import gravity, rotate, zoom


_CROSSHAIRS = (
    ('NONE', "None", "Hide the crosshair"),
    ('WALK', "Walk", "Four spaced lines like Blender's Walk Navigation"),
    ('CROSS', "Cross", "Thin plus sign"),
    ('DOT', "Dot", "Small solid dot"),
    ('CIRCLE', "Circle", "Open circle"),
    ('CROSSHAIR', "Crosshair", "Circle with crossing lines"),
)


def update_debug(prefs, context):
    stats.enabled = prefs.collision_debug


def _statistics(layout):
    head, body = layout.panel("gn_walk_statistics", default_closed=True)
    head.label(text="Collision Statistics")
    if body is None:
        return
    body.use_property_split = False
    body.label(text="Debug View samples since file load or last reset")
    if not stats.rows:
        body.label(text="Enter Walk to collect statistics")
        return
    split = body.split(factor=0.49)
    labels = split.column(align=True)
    row = split.row()
    count, total, peak = (row.column(align=True) for _ in range(3))
    labels.label(text="Operation / Reason")
    count.label(text="Count")
    total.label(text="Total (ms)")
    peak.label(text="Peak (ms)")
    for (action, reason), timing in stats.by_cost():
        name = iface(action) + (" · " + iface(reason) if reason else "")
        labels.label(text=name, translate=False)
        count.label(text=f"{timing.count:,}", translate=False)
        total.label(text=f"{timing.total:,.3f}", translate=False)
        peak.label(text=f"{timing.peak:,.3f}", translate=False)
    if stats.compared or stats.errors:
        body.label(text=f"{iface('Differences')}  {stats.mismatches:,} / {stats.compared:,}"
                        f"     {iface('Errors')}  {stats.errors:,}", translate=False)
        for issue, n in stats.differences.items():
            body.label(text=f"{iface(issue)}  {n:,}", translate=False)
    actions = body.row(align=True)
    actions.operator(GN_OT_copy_statistics.bl_idname, icon='COPYDOWN')
    actions.operator(GN_OT_reset_statistics.bl_idname, icon='LOOP_BACK')


class GN_OT_copy_statistics(bpy.types.Operator):
    bl_idname = "preferences.gizmo_navigator_copy_statistics"
    bl_label = "Copy Report"
    bl_description = "Copy timings, average costs and the last differing ray to the clipboard"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        context.window_manager.clipboard = stats.report()
        return {'FINISHED'}


class GN_OT_reset_statistics(bpy.types.Operator):
    bl_idname = "preferences.gizmo_navigator_reset_statistics"
    bl_label = "Reset Statistics"
    bl_description = "Clear recorded timings and comparisons without changing the index or settings"
    bl_options = {'INTERNAL'}

    def execute(self, context):
        stats.reset()
        if context.area:
            context.area.tag_redraw()
        return {'FINISHED'}


class GizmoNavigatorPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    if focus.SUPPORTED:
        keep_navigation_gizmos: BoolProperty(
            name="Keep Navigation Gizmos in Focus Mode", default=True,
            description="Keep visible navigation gizmos when entering Focus Mode",
            update=focus.update,
        )
    rotate_crosshair: EnumProperty(name="Crosshair", items=_CROSSHAIRS, default='WALK')
    pan_crosshair: EnumProperty(name="Crosshair", items=_CROSSHAIRS, default='WALK')

    # Keep the 1.1 property identifiers so existing dolly preferences survive.
    sensitivity: FloatProperty(
        name="Dolly Sensitivity", default=1.0, min=0.001, soft_max=10, precision=3,
        description="Multiplier for screen-relative movement at the reference depth",
    )
    reverse_horizontal: BoolProperty(name="Horizontal")
    reverse_depth: BoolProperty(name="Vertical")
    orbit_method: EnumProperty(
        name="Orbit Method", default='FOLLOW',
        items=(
            ('FOLLOW', "Follow Blender", "Use the Orbit Method in Navigation preferences"),
            ('TURNTABLE', "Turntable", "Orbit with a fixed up axis"),
            ('TRACKBALL', "Trackball", "Orbit freely with a virtual trackball"),
        ),
    )
    orbit_speed: FloatProperty(
        name="Orbit Sensitivity", default=1.0, min=0.001, soft_max=5, precision=3,
        description="Multiplier for Blender's orbit sensitivity",
    )
    orbit_pivot: EnumProperty(
        name="Orbit Pivot", default='AUTO',
        items=(
            ('AUTO', "Automatic", "Follow Orbit Around Selection, then try the center surface and depth fallback"),
            ('SURFACE', "Surface", "Use the surface under the center of the view or camera frame"),
            ('SELECTION', "Selection", "Use the selection center, falling back to the center surface"),
            ('VIEW', "View Center", "Use the view center at the current view depth"),
            ('CURSOR', "3D Cursor", "Orbit around the 3D cursor"),
        ),
    )
    show_orbit_center: BoolProperty(
        name="Show Orbit Center", default=True,
        description="Mark the fixed pivot while orbiting",
    )
    # Hidden for migration of pre-1.16 preferences, including Blender 5.x RNA storage.
    orbit_center_color: FloatVectorProperty(size=4, options={'HIDDEN'})
    zoom_target_color: FloatVectorProperty(size=4, options={'HIDDEN'})
    marker_color: FloatVectorProperty(
        name="Marker Color", subtype='COLOR_GAMMA', size=4,
        min=0.0, max=1.0, default=DEFAULT_CENTER_COLOR,
        description="Color and opacity of the Orbit center and Dolly Zoom target",
    )
    look_method: EnumProperty(
        name="Look Method",
        items=(
            ('TURNTABLE', "Turntable", "Keep a fixed up axis while looking around"),
            ('TRACKBALL', "Trackball", "Rotate freely with a virtual trackball"),
            ('FOLLOW', "Follow Blender", "Use the Orbit Method in Blender's Navigation preferences"),
        ),
        default='TURNTABLE',
    )
    look_speed: FloatProperty(
        name="Rotation Sensitivity", default=1.0, min=0.001, soft_max=5, precision=3,
        description="Rotation multiplier at a 50 mm viewport lens. Look speed adapts to the projected image scale",
    )
    invert_roll: BoolProperty(
        name="Invert Roll Direction", description="Reverse the direction of horizontal mouse movement when rolling",
    )
    walk_speed: FloatProperty(
        name="Walk & Fly Speed", unit='VELOCITY', default=4.0, min=0.01, max=100, precision=5,
        description="Shared movement speed for Walk and Fly before wheel and key modifiers",
    )
    speed_factor: FloatProperty(
        name="Speed Factor", default=2.0, min=1.0, soft_max=10.0, max=100.0, precision=2,
        description="Multiply speed when moving fast or double-tapping a direction, divide it when moving slowly",
    )
    use_gravity: BoolProperty(default=False, options={'HIDDEN'})
    navigation_mode: EnumProperty(
        name="Navigation Mode",
        items=(
            ('WALK', "Walk", "Follow the ground and jump over obstacles", 1),
            ('FLY', "Fly", "Move freely in the direction of the view", 0),
        ),
        get=gravity.get_mode, set=gravity.set_mode, default='FLY',
        description="Movement mode for Rotate View. A confirmed mode change is remembered for this session",
    )
    use_collision: BoolProperty(
        name="Enable by Default", default=True, update=gravity.reset_collision,
        description="Block walls and low overhead obstacles in Walk mode until toggled during navigation",
    )
    body_radius: FloatProperty(
        name="Body Radius", default=0.20, min=0.0, soft_max=0.5, subtype='DISTANCE', unit='LENGTH',
        description="Clearance from walls when walking, sliding or jumping. Zero tests the center only",
    )
    collision_debug: BoolProperty(
        name="Debug View", default=False, update=update_debug,
        description="Show Walk contacts and ray counts, and collect collision timings across Walk sessions",
    )
    compare_rays: BoolProperty(
        name="Compare Native Rays", default=False,
        description="Check up to four indexed Walk rays per second against native queries. May slow large scenes",
    )
    view_height: FloatProperty(
        name="View Height", default=1.6, min=0.01, soft_max=5, subtype='DISTANCE',
        unit='LENGTH', precision=4, update=gravity.reset_height,
        description="Initial eye height and the height restored by Reset View Height",
    )
    jump_height: FloatProperty(
        name="Jump Height", default=1.25, min=0.0, soft_max=3, subtype='DISTANCE', unit='LENGTH',
    )
    use_ground_level: BoolProperty(
        name="Ground Level", default=True,
        description="Use a fallback floor in Walk when there is no walkable surface below. "
                    "Disable to stay at the last supported height over empty space",
    )
    ground_level: FloatProperty(
        name="Ground Level", default=0.0, subtype='DISTANCE', unit='LENGTH', precision=4,
        description="World Z coordinate of the fallback floor. Real floors take priority even below this level",
    )
    gravity_strength: FloatProperty(
        name="Gravity Strength", default=24.0, min=0.01, soft_max=100, unit='ACCELERATION',
        description="Downward acceleration. Higher values shorten jumps without changing their height",
    )
    ground_inertia: FloatProperty(
        name="Ground Inertia", default=100, min=0, max=200, subtype='PERCENTAGE', precision=0,
        description="Ease into and out of ground movement. Zero gives immediate starts and stops",
    )
    flight_inertia: FloatProperty(
        name="Flight Inertia", default=50, min=0, max=200, subtype='PERCENTAGE', precision=0,
        description="Ease into changes in flight speed and direction. Zero gives immediate starts and stops",
    )
    step_height: FloatProperty(
        name="Max Step Height", default=DEFAULT_STEP_HEIGHT, min=0, soft_max=1, subtype='DISTANCE', unit='LENGTH',
        description="Largest change in floor height to follow as a step",
    )
    ground_radius: FloatProperty(
        name="Ground Radius", default=0.15, min=0, soft_max=0.5, subtype='DISTANCE', unit='LENGTH',
        description="Radius of the support probes around the feet. Zero uses the center ray only",
    )
    air_control: FloatProperty(
        name="Air Control", default=30, min=0, max=100, subtype='PERCENTAGE', precision=0,
        description="Steering while airborne, from launch momentum only to immediate steering",
    )
    head_bob: FloatProperty(
        name="Head Bob", default=100, min=0, max=200, subtype='PERCENTAGE', precision=0,
        description="Camera sway during grounded movement. Set to zero to disable",
    )
    sprint_fov: FloatProperty(
        name="Sprint FOV", default=10.0, min=0, max=100, soft_max=30, subtype='PERCENTAGE', precision=0,
        description="Maximum increase in visible width while sprinting forward. Reduced at low speeds and narrow angles of view, halved in Fly. Zero disables the effect",
    )
    landing_impact: FloatProperty(
        name="Landing Impact", default=100, min=0, max=200, subtype='PERCENTAGE', precision=0,
        description="Camera dip on landing and on entering Walk mode at standing height",
    )
    height_transition: FloatProperty(
        name="Height Transition", default=0.2, min=0, max=1, unit='TIME_ABSOLUTE',
        description="Time to stand up or reset View Height in seconds",
    )
    step_smoothing: FloatProperty(
        name="Step Smoothing", default=0.1, min=0, max=1, unit='TIME_ABSOLUTE',
        description="Time to ease over a step in seconds",
    )
    lens_speed: FloatProperty(
        name="Focal Length Sensitivity", default=1.0, min=0.001, soft_max=5, precision=3,
        description="At 1.0, drag 160 pixels along the Zoom Axis to double the focal length",
    )

    viewport_lens: FloatProperty(
        name="Default Viewport Lens", subtype='DISTANCE_CAMERA', unit='CAMERA',
        default=50.0, min=1.0, max=250.0, precision=3,
        description="Focal length in millimeters for resetting the 3D viewport",
    )
    camera_lens: FloatProperty(
        name="Default Camera Lens", subtype='DISTANCE_CAMERA', unit='CAMERA',
        default=50.0, min=1.0, soft_max=500.0, precision=3,
        description="Focal length in millimeters for resetting a perspective camera",
    )

    zoom_mode: EnumProperty(
        name="Default Zoom Mode", default='DOLLY', items=zoom.MODES,
        description="Initial mode for Zoom View. A tap switches modes for the current session",
        update=zoom.reset_mode,
    )
    dolly_target: EnumProperty(
        name="Default Dolly Zoom Target", default='SELECTION', items=zoom.TARGETS,
        description="Initial depth reference for Dolly Zoom in this session",
        update=zoom.reset_target,
    )
    show_zoom_target: BoolProperty(
        name="Show Dolly Zoom Target", default=True,
        description="Mark the point whose projected scale stays fixed",
    )
    crosshair_color: FloatVectorProperty(
        name="Crosshair Color", subtype='COLOR_GAMMA', size=4,
        min=0.0, max=1.0, default=(1, 1, 1, 1),
        description="Color and opacity of the Rotate View and Pan View crosshairs",
    )

    def draw(self, context):
        header, body = self.layout.box().panel("gizmo_navigator_general", default_closed=False)
        header.label(text="General")
        if body is not None:
            body.use_property_split = True
            body.use_property_decorate = False
            if focus.SUPPORTED:
                body.prop(self, 'keep_navigation_gizmos')
            body.prop(self, 'marker_color')
            body.prop(self, 'crosshair_color')
        for key, title, icon, properties in (
            ('rotate', "Rotate View", 'ORIENTATION_GIMBAL',
             ('look_speed', 'navigation_mode', 'walk_speed', 'speed_factor', 'invert_roll', 'look_method', 'rotate_crosshair')),
            ('zoom', "Zoom View", 'VIEW_ZOOM',
             ('lens_speed', 'zoom_mode', 'viewport_lens', 'camera_lens')),
            ('pan', "Pan View", 'VIEW_PAN', ('sensitivity',)),
        ):
            header, body = self.layout.box().panel("gizmo_navigator_" + key, default_closed=False)
            header.label(text=title, text_ctxt="Operator", icon=icon)
            if body is not None:
                body.use_property_split = True
                body.use_property_decorate = False
                for prop in properties:
                    if prop in {'navigation_mode', 'zoom_mode'}:
                        body.row(align=True).prop(self, prop, expand=True)
                    else:
                        body.prop(self, prop)
                if key == 'rotate':
                    head, settings = body.box().panel("gn_gravity", default_closed=True)
                    head.label(text="Walk & Fly")
                    if settings is not None:
                        settings.use_property_split = True
                        settings.use_property_decorate = False
                        for prop in ('view_height', 'jump_height', 'step_height'):
                            settings.prop(self, prop)
                        level = settings.split(factor=0.4)
                        level.use_property_split = False
                        label = level.row()
                        label.alignment = 'RIGHT'
                        label.prop(self, 'use_ground_level')
                        value = level.row()
                        value.enabled = self.use_ground_level
                        value.prop(self, 'ground_level', text="")
                        for prop in ('gravity_strength', 'ground_inertia', 'flight_inertia', 'air_control'):
                            settings.prop(self, prop)
                        head, collision = settings.panel("gn_collision", default_closed=True)
                        head.label(text="Collision")
                        if collision is not None:
                            collision.use_property_split = True
                            collision.use_property_decorate = False
                            collision.prop(self, 'use_collision')
                            collision.prop(self, 'ground_radius')
                            collision.prop(self, 'body_radius')
                            collision.prop(self, 'collision_debug')
                            if self.collision_debug:
                                collision.prop(self, 'compare_rays')
                                _statistics(collision)
                        head, motion = settings.panel("gn_camera_motion", default_closed=True)
                        head.label(text="Camera Motion")
                        if motion is not None:
                            motion.use_property_split = True
                            motion.use_property_decorate = False
                            for prop in ('head_bob', 'sprint_fov', 'landing_impact', 'height_transition', 'step_smoothing'):
                                motion.prop(self, prop)
                if key == 'zoom':
                    body.separator()
                    body.prop(self, "dolly_target")
                    body.prop(self, "show_zoom_target")
                if key == 'pan':
                    col = body.column(heading="Invert Dolly Direction", align=True)
                    col.prop(self, "reverse_horizontal")
                    col.prop(self, "reverse_depth")
                    body.prop(self, "pan_crosshair")
                    body.separator()
                    for prop in ('orbit_speed', 'orbit_pivot', 'orbit_method', 'show_orbit_center'):
                        body.prop(self, prop)
        self.layout.operator_context = 'INVOKE_DEFAULT'
        self.layout.operator(GN_OT_restore_settings.bl_idname, icon='LOOP_BACK')
        keymap.draw(self.layout, self)


# Take the list before keymap adds its bindings and activation behaviors.
_SETTINGS = tuple(GizmoNavigatorPreferences.__annotations__)
keymap.add_properties(GizmoNavigatorPreferences)


class GN_OT_restore_settings(bpy.types.Operator):
    bl_idname = "preferences.gizmo_navigator_restore_settings"
    bl_label = "Restore Default Settings"
    bl_description = "Reset all Gizmo Navigator settings and session overrides, keeping shortcuts unchanged"
    bl_options = {'INTERNAL'}

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        prefs = context.preferences.addons[__package__].preferences
        for name in _SETTINGS:
            if prefs.is_property_set(name):
                prefs.property_unset(name)
        gravity._SESSION.clear()
        zoom._SESSION.clear()
        rotate.reset_speed()
        update_debug(prefs, context)
        focus.update(prefs, context)
        context.preferences.is_dirty = True
        if context.area:
            context.area.tag_redraw()
        return {'FINISHED'}
