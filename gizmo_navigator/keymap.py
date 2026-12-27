# SPDX-License-Identifier: GPL-3.0-or-later
import bpy
from bpy.props import EnumProperty, StringProperty
from .right_mouse import MODE_MAPS, VIEW3D_OT_gizmo_navigator_right
from .translations import iface


# Independent launchers live in the 3D View keymap. Modal bindings are local
# to a running gesture and the drag button stays in the gizmo keymaps.
SHORTCUTS = {
    'start_rotate': 'view3d.gizmo_navigator_rotate',
    'start_zoom': 'view3d.gizmo_navigator_zoom',
    'start_pan': 'view3d.gizmo_navigator_pan',
}
DEFAULT_BEHAVIOR = {
    'start_rotate': 'CLICK_OR_DRAG', 'start_zoom': 'DRAG', 'start_pan': 'CLICK_OR_DRAG',
}
_KEY_ACTIONS = (
    ('PRESS', "Press", "Press once to start and continue after release"),
    ('HOLD', "Hold", "Start immediately and confirm on release"),
)
_MOUSE_ACTIONS = _KEY_ACTIONS + (
    ('CLICK', "Click", "Start after clicking and releasing the button"),
    ('DRAG', "Drag", "Start after passing the drag threshold and confirm on release"),
    ('CLICK_OR_DRAG', "Click or Drag", "Click to stay in navigation or drag and release to confirm"),
)
_EVENTS_BY_ACTION = {
    'PRESS': ('PRESS',), 'HOLD': ('PRESS',), 'CLICK': ('CLICK',),
    'DRAG': ('CLICK_DRAG',), 'CLICK_OR_DRAG': ('CLICK', 'CLICK_DRAG'),
}
_MOD_ORDER = ('CTRL', 'SHIFT', 'ALT')
GROUPS = {
    'General': (
        ('trigger', 'Gizmo Activation Button', 'RIGHTMOUSE'),
        ('start_rotate', 'Rotate View', 'ALT+RIGHTMOUSE'),
        ('start_zoom', 'Zoom View', 'SHIFT+ALT+RIGHTMOUSE'),
        ('start_pan', 'Pan View', 'SHIFT+ALT+MIDDLEMOUSE'),
    ),
    'Rotate View': (
        ('roll', 'Roll', 'TAB'),
        ('correct', 'Z Axis Correction', 'Z'),
        ('precise', 'Precision', 'CTRL'),
        ('roll_snap', 'Snap Roll', 'SHIFT'),
        ('forward', 'Move Forward', 'W'),
        ('left', 'Move Left', 'A'),
        ('back', 'Move Backward', 'S'),
        ('right', 'Move Right', 'D'),
        ('up', 'Move Up', 'E'),
        ('down', 'Move Down', 'Q'),
        ('gravity', 'Toggle Walk / Fly', 'G'),
        ('jump', 'Jump / Move Up', 'SPACE'),
        ('collision', 'Toggle Collision', 'C'),
        ('height_reset', 'Reset View Height', 'H'),
        ('fast', 'Fast', 'SHIFT'),
        ('slow', 'Slow', 'ALT'),
        ('increase', 'Increase Speed', 'WHEELUPMOUSE'),
        ('decrease', 'Decrease Speed', 'WHEELDOWNMOUSE'),
    ),
    'Zoom View': (
        ('zoom_mode', 'Switch Zoom Mode', 'TAB'),
        ('zoom_target', 'Cycle Dolly Zoom Target', 'T'),
        ('lens_precision', 'Precision', 'SHIFT'),
        ('lens_snap', 'Snap', 'CTRL'),
        ('compare', 'Compare Original', 'SPACE'),
        ('reset', 'Reset Focal Length', 'BACK_SPACE'),
    ),
    'Pan View': (
        ('pan_fast', 'Fast', 'SHIFT'),
        ('pan_slow', 'Slow', 'ALT'),
        ('plane', 'Pan (XY)', 'SPACE'),
        ('orbit', 'Orbit', 'TAB'),
        ('orbit_precision', 'Orbit Precision', 'CTRL'),
    ),
}
ACTIONS = {key: (title, label, default)
           for title, rows in GROUPS.items() for key, label, default in rows}
BUTTONS = {'LEFTMOUSE', 'MIDDLEMOUSE', 'RIGHTMOUSE', 'BUTTON4MOUSE', 'BUTTON5MOUSE',
           'BUTTON6MOUSE', 'BUTTON7MOUSE'}
MODIFIERS = set(_MOD_ORDER)
_MOD_ACTIONS = {'fast', 'slow', 'precise', 'roll_snap', 'lens_precision', 'lens_snap',
                'pan_fast', 'pan_slow', 'plane', 'orbit_precision'}
_WHEEL = {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'}
_EVENTS = bpy.types.Event.bl_rna.properties['type'].enum_items
_NAMES = {e.identifier: e.name for e in _EVENTS}
_NAMES.update(CTRL='Ctrl', ALT='Alt', SHIFT='Shift')
_KEYBOARD = {e.identifier for e in _EVENTS if 32 <= e.value < 256 or 300 <= e.value <= 323}
_RECORDABLE = (_KEYBOARD - {'OSKEY', 'HYPER', 'LINE_FEED'}) | BUTTONS | MODIFIERS | _WHEEL
_RECORDING = None
_keymaps = []
_shortcut_items = []
_RIGHT_HINT = "Right-click opens the context menu. Right-drag starts navigation"


def _preferences(context):
    addon = context.preferences.addons.get(__package__)
    return addon.preferences if addon else None


def _update_trigger(self, context):
    for _, item in _keymaps:
        item.type = self.key_trigger


def _clear_shortcuts():
    for km, item in _shortcut_items:
        km.keymap_items.remove(item)
    _shortcut_items.clear()


def _mouse(binding):
    return binding.rsplit('+', 1)[-1] in BUTTONS


def _behavior_prop(action, binding):
    return ('mouse_' if _mouse(binding) else 'keyboard_') + action


def _behavior(prefs, action):
    binding = getattr(prefs, 'key_' + action)
    if binding == 'RIGHTMOUSE':
        return 'DRAG'
    return getattr(prefs, _behavior_prop(action, binding))


def _shared(prefs, action, binding):
    return next((other for other in SHORTCUTS if other != action and binding
                 and getattr(prefs, 'key_' + other) == binding), None)


def _right_action(prefs):
    # Older profiles could share Click and Drag. Keep an explicit Drag
    # assignment active without changing either stored preference.
    matches = [action for action in SHORTCUTS if getattr(prefs, 'key_' + action) == 'RIGHTMOUSE']
    return next((a for a in matches if getattr(prefs, 'mouse_' + a) == 'DRAG'),
                matches[0] if matches else None)


def _update_shortcuts(prefs, context):
    _clear_shortcuts()
    kc = context.window_manager.keyconfigs.addon
    if not kc or not prefs:
        return
    right_action = _right_action(prefs)
    for action, operator in SHORTCUTS.items():
        binding = getattr(prefs, 'key_' + action)
        if not binding:
            continue
        if binding == 'RIGHTMOUSE':
            if action == right_action:
                for name in MODE_MAPS:
                    km = kc.keymaps.new(name=name, space_type='EMPTY', region_type='WINDOW')
                    item = km.keymap_items.new(VIEW3D_OT_gizmo_navigator_right.bl_idname,
                                                binding, 'PRESS', head=True)
                    item.properties.keymap = name
                    _shortcut_items.append((km, item))
            continue
        *mods, key = binding.split('+')
        if key not in (_KEYBOARD | BUTTONS) or key not in _RECORDABLE:
            continue
        km = kc.keymaps.new(name='3D View', space_type='VIEW_3D', region_type='WINDOW')
        behavior = _behavior(prefs, action)
        # Use Blender's own click/drag threshold, including tablet preferences.
        for value in _EVENTS_BY_ACTION[behavior]:
            item = km.keymap_items.new(operator, key, value, head=True,
                                        ctrl='CTRL' in mods, shift='SHIFT' in mods, alt='ALT' in mods)
            if behavior == 'HOLD' or value == 'CLICK_DRAG':
                item.properties.release_key = key
            _shortcut_items.append((km, item))


def add_properties(cls):
    # Display the effective behavior even for saved pre-1.37 assignments.
    cls.__annotations__['right_drag_behavior'] = EnumProperty(
        name="Activation Behavior", description=_RIGHT_HINT,
        items=(('DRAG', "Drag", _RIGHT_HINT),), options={'HIDDEN', 'SKIP_SAVE'})
    for name, (_, label, default) in ACTIONS.items():
        options = {'update': _update_trigger} if name == 'trigger' else {}
        if name in SHORTCUTS:
            options['update'] = _update_shortcuts
            for prefix, items, default_mode in (('keyboard_', _KEY_ACTIONS, 'PRESS'),
                                                ('mouse_', _MOUSE_ACTIONS, DEFAULT_BEHAVIOR[name])):
                cls.__annotations__[prefix + name] = EnumProperty(
                    name="Activation Behavior", items=items, default=default_mode,
                    options={'HIDDEN'}, update=_update_shortcuts)
        cls.__annotations__['key_' + name] = StringProperty(
            name=label, default=default, options={'HIDDEN'}, **options)


def _event_key(event):
    suffix = event.type.rsplit('_', 1)[-1]
    return suffix if suffix in MODIFIERS else event.type


def _binding(prefs, name):
    key = getattr(prefs, 'key_' + name, ACTIONS[name][2])
    if prefs and name in {'gravity', 'jump', 'height_reset', 'collision'} and not prefs.is_property_set('key_' + name):
        if any(other != name and getattr(prefs, 'key_' + other) == key
               for other, _, _ in GROUPS['Rotate View']):
            return ''
    if prefs and name in {'zoom_mode', 'zoom_target'} and not prefs.is_property_set('key_' + name):
        # Keep pre-1.13 assignments intact, including the gizmo activation button.
        if prefs.key_trigger == key or any(other != name and getattr(prefs, 'key_' + other) == key
                                           for other, _, _ in GROUPS['Zoom View']):
            return ''
    # Pre-1.9.2 users may have assigned Space elsewhere in this gizmo.
    if prefs and name in {'plane', 'compare'} and not prefs.is_property_set('key_' + name):
        siblings = GROUPS[ACTIONS[name][0]]
        if any(other not in {name, 'orbit_precision'} and getattr(prefs, 'key_' + other) == key
               for other, _, _ in siblings):
            return 'CTRL' if name == 'plane' else 'R'
    if prefs and name == 'orbit_precision' and not prefs.is_property_set('key_orbit_precision'):
        # An existing Fast or Orbit binding may already occupy Ctrl.
        if key in {prefs.key_pan_fast, prefs.key_orbit}:
            return prefs.key_plane
    if prefs and name == 'orbit' and not prefs.is_property_set('key_orbit'):
        used = {prefs.key_trigger, prefs.key_plane, prefs.key_pan_fast, prefs.key_pan_slow,
                prefs.key_orbit_precision}
        if key in used:
            return next(k for k in ('O', 'SPACE', 'F', 'G', 'B') if k not in used)
    return key


class Bindings:
    def __init__(self, prefs):
        for name in ACTIONS:
            if name not in SHORTCUTS:
                setattr(self, name, _binding(prefs, name))
        self.moves = {self.forward: 'W', self.left: 'A', self.back: 'S',
                      self.right: 'D', self.up: 'E', self.down: 'Q',
                      self.increase: 'WHEELUPMOUSE', self.decrease: 'WHEELDOWNMOUSE'}
        self.held = set()
        self.direct = False
        self.blocked_mods = set()
        self.launch_key = None

    def begin(self, event, shortcut, release_key=''):
        self.direct = shortcut and not release_key
        if release_key:
            self.trigger = release_key
        if shortcut:
            # Ignore key-repeat and the initial release, even for e.g. Shift+W.
            self.launch_key = event.type if self.direct and event.value == 'PRESS' else None
            self.blocked_mods = {k for k in MODIFIERS if getattr(event, k.lower())}
        else:
            self.update(event)

    def _uses(self, mode, button):
        group = {'LOOK': 'Rotate View', 'LENS': 'Zoom View', 'DOLLY': 'Pan View'}[mode]
        return any(getattr(self, name) == button for name, _, _ in GROUPS[group])

    def confirm_key(self, mode):
        if not self.direct:
            return self.trigger
        return 'RET' if self._uses(mode, 'LEFTMOUSE') else 'LEFTMOUSE'

    def cancel_key(self, mode):
        if (not self.direct and self.trigger == 'RIGHTMOUSE') or self._uses(mode, 'RIGHTMOUSE'):
            return 'ESC'
        return 'RIGHTMOUSE'

    def update(self, event):
        if not self.direct and event.type == self.trigger and event.is_repeat:
            return False
        if event.type == self.launch_key:
            if event.value == 'RELEASE':
                self.launch_key = None
                return False
            if event.is_repeat:
                return False
            self.launch_key = None
        if event.value == 'PRESS':
            self.held.add(event.type)
        elif event.value == 'RELEASE':
            self.held.discard(event.type)
            self.blocked_mods.discard(_event_key(event))
        return True

    def active(self, key, event):
        if not key:
            return False
        if key in MODIFIERS:
            return key not in self.blocked_mods and getattr(event, key.lower())
        return key in self.held


def _key_name(key):
    if not key:
        return iface("Not Assigned")
    return " + ".join(_NAMES.get(part, part) for part in key.split('+'))


def _problem(prefs, action, key, behavior=None):
    if not key:
        return "Choose a mouse button" if action == 'trigger' else None
    if action in SHORTCUTS:
        behavior = behavior or ('HOLD' if _mouse(key) else 'PRESS')
        for other in SHORTCUTS:
            if other == action or key != getattr(prefs, 'key_' + other):
                continue
            if key == 'RIGHTMOUSE' or {behavior, _behavior(prefs, other)} != {'CLICK', 'DRAG'}:
                return f"{_key_name(key)} — {iface('Already used by')} {iface(ACTIONS[other][1])}"
        return None
    from .navigation.zoom import _LENS_KEYS
    group = ACTIONS[action][0]
    if action == 'trigger' and key not in BUTTONS:
        return "Choose a mouse button"
    if key in MODIFIERS and action not in _MOD_ACTIONS:
        return "Choose a non-modifier key or a mouse button"
    if key in _WHEEL and action not in {'increase', 'decrease'}:
        return "The wheel is reserved for speed changes"
    if key in {'RET', 'NUMPAD_ENTER'}:
        return "Enter is reserved for confirmation during keyboard navigation"
    if group == 'Zoom View' and (key in _LENS_KEYS or (key == 'BACK_SPACE' and action != 'reset')):
        return "Reserved for numeric input"
    for other, (section, label, _) in ACTIONS.items():
        if other in SHORTCUTS or other == action or (section != group and 'trigger' not in (other, action)):
            continue
        # A speed modifier doubles as a roll snap key in the default layout.
        if 'roll_snap' in (action, other) and {action, other} & {'fast', 'slow'}:
            continue
        # Pan and slow movement are inactive while orbiting.
        if 'orbit_precision' in (action, other) and {action, other} & {'plane', 'pan_slow'}:
            continue
        if _binding(prefs, other) == key:
            return f"{_NAMES[key]} — {iface('Already used by')} {iface(section)} / {iface(label)}"
    return None


def _assign(operator, context, action, key, behavior=None):
    prefs = _preferences(context)
    if action in SHORTCUTS and key == 'RIGHTMOUSE':
        behavior = 'DRAG'
    elif action in SHORTCUTS and key and behavior is None:
        behavior = 'HOLD' if _mouse(key) else 'PRESS'
    problem = _problem(prefs, action, key, behavior)
    if problem:
        operator.report({'WARNING'}, problem)
        return {'CANCELLED'}
    if behavior:
        setattr(prefs, _behavior_prop(action, key), behavior)
    setattr(prefs, 'key_' + action, key)
    context.preferences.is_dirty = True
    return {'FINISHED'}


class GN_OT_record_key(bpy.types.Operator):
    bl_idname = "preferences.gizmo_navigator_record"
    bl_label = "Assign Shortcut"
    bl_options = {'INTERNAL', 'BLOCKING'}
    action: StringProperty()

    @classmethod
    def description(cls, context, properties):
        if properties.action in SHORTCUTS:
            if _binding(_preferences(context), properties.action) == 'RIGHTMOUSE':
                if _right_action(_preferences(context)) != properties.action:
                    return iface("Inactive. Right-click is reserved for the context menu. Assign another shortcut")
                return iface(_RIGHT_HINT)
            return iface("Assign a 3D View shortcut with optional Ctrl, Shift or Alt. Esc cancels")
        return iface("Press a key or mouse button. Esc cancels")

    def invoke(self, context, event):
        global _RECORDING
        self.pending = None
        _RECORDING = (self.action, None)
        context.area.tag_redraw()
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def cancel(self, context):
        global _RECORDING
        _RECORDING = None
        if context.area:
            context.area.tag_redraw()

    def modal(self, context, event):
        global _RECORDING
        if event.type in {'ESC', 'WINDOW_DEACTIVATE'}:
            self.cancel(context)
            return {'CANCELLED'}
        if event.value != 'PRESS' or event.is_repeat:
            return {'RUNNING_MODAL'}
        if self.pending:
            self.cancel(context)
            if event.type in {'RET', 'NUMPAD_ENTER'}:
                return _assign(self, context, self.action, *self.pending)
            return {'CANCELLED'}
        key = _event_key(event)
        if key not in _RECORDABLE:
            return {'RUNNING_MODAL'}
        if self.action in SHORTCUTS:
            if key in MODIFIERS:
                return {'RUNNING_MODAL'}
            if key not in (_KEYBOARD | BUTTONS) or event.oskey:
                self.report({'WARNING'}, "Choose a key or mouse button with optional Ctrl, Shift or Alt")
                return {'RUNNING_MODAL'}
            mods = [k for k in _MOD_ORDER if getattr(event, k.lower())]
            key = '+'.join((*mods, key))
            prefs = _preferences(context)
            other = _shared(prefs, self.action, key)
            if key != 'RIGHTMOUSE' and other and _behavior(prefs, other) in {'CLICK', 'DRAG'}:
                # Sharing requires a non-Hold binding. Never enable it implicitly.
                pair = 'DRAG' if _behavior(prefs, other) == 'CLICK' else 'CLICK'
                if not _problem(prefs, self.action, key, pair):
                    self.pending = (key, pair)
                    _RECORDING = (self.action, pair)
                    context.area.tag_redraw()
                    return {'RUNNING_MODAL'}
        self.cancel(context)
        return _assign(self, context, self.action, key)


class GN_OT_clear_key(bpy.types.Operator):
    bl_idname = "preferences.gizmo_navigator_clear"
    bl_label = "Clear Shortcut"
    bl_options = {'INTERNAL'}
    action: StringProperty()

    def execute(self, context):
        if self.action not in ACTIONS or self.action == 'trigger':
            return {'CANCELLED'}
        return _assign(self, context, self.action, '')


class GN_OT_reset_key(bpy.types.Operator):
    bl_idname = "preferences.gizmo_navigator_reset"
    bl_label = "Restore Default Shortcut"
    bl_options = {'INTERNAL'}
    action: StringProperty()

    def invoke(self, context, event):
        if self.action:
            return self.execute(context)
        return context.window_manager.invoke_confirm(
            self, event, title=iface("Restore All Shortcuts"), confirm_text=iface("Restore"))

    def execute(self, context):
        if self.action:
            return _assign(self, context, self.action, ACTIONS[self.action][2],
                           DEFAULT_BEHAVIOR.get(self.action))
        prefs = _preferences(context)
        for name, (_, _, default) in ACTIONS.items():
            if name in SHORTCUTS:
                setattr(prefs, 'mouse_' + name, DEFAULT_BEHAVIOR[name])
                setattr(prefs, 'keyboard_' + name, 'PRESS')
            setattr(prefs, 'key_' + name, default)
        context.preferences.is_dirty = True
        return {'FINISHED'}


def draw(layout, prefs):
    header, panel = layout.box().panel("gizmo_navigator_keys", default_closed=True)
    header.label(text="Keymap")
    if panel is None:
        return
    panel.use_property_split = False
    for title, items in GROUPS.items():
        if title == 'General':
            body = panel
        else:
            head, body = panel.box().panel("gn_keys_" + items[0][0], default_closed=True)
            head.label(text=title, text_ctxt="Operator")
            if body is None:
                continue
        for action, label, default in items:
            key = _binding(prefs, action)
            row = body.split(factor=0.4)
            caption = row.row()
            caption.alignment = 'RIGHT'
            caption.label(text=label)
            controls = row.row(align=True)
            controls.operator_context = 'INVOKE_DEFAULT'
            recording = _RECORDING is not None and _RECORDING[0] == action
            pairing = _RECORDING[1] if recording else None
            if pairing:
                text = iface("Share as {mode}? Enter / Esc").format(mode=iface(pairing.title()))
            elif recording:
                text = "Press a Shortcut…" if action in SHORTCUTS else "Press a Key…"
            else:
                text = _key_name(key)
            changed = key != default
            if key == 'RIGHTMOUSE' and action in SHORTCUTS and _right_action(prefs) != action:
                controls.alert = True
                text = iface("Inactive") + " · " + text if not recording else text
            group = controls
            if key and action in SHORTCUTS and not pairing:
                changed |= _behavior(prefs, action) != DEFAULT_BEHAVIOR[action]
                group = controls.split(factor=0.62, align=True)
            group.operator(GN_OT_record_key.bl_idname, text=text, depress=recording).action = action
            if key and action in SHORTCUTS and not pairing:
                dropdown = group.row(align=True)
                # A shared click/drag pair has no other compatible behavior.
                dropdown.enabled = key != 'RIGHTMOUSE' and not _shared(prefs, action, key)
                prop = 'right_drag_behavior' if key == 'RIGHTMOUSE' else _behavior_prop(action, key)
                dropdown.prop(prefs, prop, text="")
            if key and action != 'trigger':
                controls.operator(GN_OT_clear_key.bl_idname, text="", icon='X').action = action
            reset = controls.row(align=True)
            reset.enabled = changed
            reset.operator(GN_OT_reset_key.bl_idname, text="", icon='LOOP_BACK').action = action
    panel.operator_context = 'INVOKE_DEFAULT'
    panel.operator(GN_OT_reset_key.bl_idname, text="Restore All Shortcuts", icon='LOOP_BACK').action = ""


def register():
    from .operators import VIEW3D_OT_gizmo_navigator, VIEW3D_OT_gizmo_navigator_camera
    prefs = _preferences(bpy.context)
    trigger = prefs.key_trigger if prefs else 'RIGHTMOUSE'
    kc = bpy.context.window_manager.keyconfigs.addon
    _update_shortcuts(prefs, bpy.context)
    if kc:
        # The orientation sphere uses a different native gizmo keymap.
        for name in ('Generic Gizmo', 'Generic Gizmo Click Drag'):
            km = kc.keymaps.new(name=name, space_type='EMPTY', region_type='WINDOW')
            for op in (VIEW3D_OT_gizmo_navigator, VIEW3D_OT_gizmo_navigator_camera):
                for shift in (False, True):
                    for ctrl, alt in ((False, False), (True, False), (False, True), (True, True)):
                        item = km.keymap_items.new(op.bl_idname, trigger, 'PRESS',
                                                   shift=shift, ctrl=ctrl, alt=alt, head=True)
                        _keymaps.append((km, item))


def unregister():
    global _RECORDING
    _RECORDING = None
    _clear_shortcuts()
    for km, item in _keymaps:
        km.keymap_items.remove(item)
    _keymaps.clear()
