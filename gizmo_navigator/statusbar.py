# SPDX-License-Identifier: GPL-3.0-or-later
import sys
import bpy
from .keymap import _NAMES
from .translations import iface
from .utils.units import speed_text


_ICONS = set(bpy.types.UILayout.bl_rna.functions['label'].parameters['icon'].enum_items.keys())
_ALIASES = {
    'RIGHTMOUSE': 'MOUSE_RMB', 'LEFTMOUSE': 'MOUSE_LMB', 'MIDDLEMOUSE': 'MOUSE_MMB',
    'RET': 'EVENT_RETURN', 'SPACE': 'EVENT_SPACEKEY', 'BACK_SPACE': 'EVENT_BACKSPACE',
    'WHEELUPMOUSE': 'MOUSE_MMB_SCROLL', 'WHEELDOWNMOUSE': 'MOUSE_MMB_SCROLL',
    'NUMPAD_ENTER': 'EVENT_PADENTER', 'NUMPAD_PERIOD': 'EVENT_PADPERIOD',
    'NUMPAD_MINUS': 'EVENT_PADMINUS', 'NUMPAD_PLUS': 'EVENT_PADPLUS',
    'NUMPAD_SLASH': 'EVENT_PADSLASH', 'NUMPAD_ASTERIX': 'EVENT_PADASTER',
    **{f'BUTTON{i}MOUSE': f'EVENT_MOUSE_{i}' for i in range(4, 8)},
    **{f'NUMPAD_{i}': f'EVENT_PAD{i}' for i in range(10)},
    **{k: 'EVENT_' + k + 'KEY' for k in 'ZERO ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE'.split()},
}


# Blender draws event keycaps at 1x, 1.5x or 2x the standard icon width.
# An icon-only label already includes some padding. Size the slot by the
# resolved icon so key aliases and user bindings get the same spacing.
_WIDE_ICONS = {
    'EVENT_ESC', 'EVENT_DEL', 'EVENT_HOME', 'EVENT_END', 'EVENT_PAGEUP',
    'EVENT_PAGEDOWN', 'EVENT_BACKSPACE', 'EVENT_PAUSE', 'EVENT_INSERT',
    'EVENT_HYPER', 'EVENT_APP',
    *(f'EVENT_F{i}' for i in range(10, 25)),
    *(icon for icon in _ALIASES.values() if icon.startswith('EVENT_PAD')),
}
if sys.platform != 'darwin':
    _WIDE_ICONS.update({'EVENT_CTRL', 'EVENT_ALT', 'EVENT_OS'})


def _key(row, key):
    icon = _ALIASES.get(key, 'EVENT_' + key)
    if icon not in _ICONS:
        icon = 'EVENT_' + key.replace('_', '')
    if icon not in _ICONS:
        row.label(text=_NAMES.get(key, key))
        return
    cap = row.row(align=True)
    if icon == 'EVENT_SPACEKEY':
        cap.scale_x = 1.4
    elif icon in _WIDE_ICONS:
        cap.scale_x = 1.25
    cap.label(text="", icon=icon)


def _hints(mode, gesture, units, compact=False):
    k = gesture.keys
    confirm = k.confirm_key(mode)
    hints = [(confirm, "Confirm"), (k.cancel_key(mode), "Cancel")]
    if mode == 'LOOK':
        walk = gesture.walk
        hints.extend(((k.roll, "Roll"), (k.correct, "Z Axis Correction"),
                      ((k.forward, k.left, k.back, k.right), "Move")))
        if walk.enabled:
            hints.extend(((k.jump, "Jump / ×2 Fly"),
                          ((k.up, k.down), "View Height"),
                          (k.height_reset, "Reset View Height"),
                          (k.gravity, "Mode: Walk"),
                          (k.collision, "Collision: On" if walk.collision else "Collision: Off")))
        else:
            hints.extend(((k.jump, "Up / ×2 Walk"),
                          ((k.up, k.down), "Up/Down" if k.up and k.down else "Up" if k.up else "Down"),
                          (k.gravity, "Mode: Fly")))
        if gesture.rolling:
            hints.extend(((k.roll_snap, "Snap"), (k.precise, "Precision")))
        else:
            hints.extend(((k.fast, "Fast"), (k.slow, "Slow"), (k.precise, "Precision")))
        if (k.increase, k.decrease) == ('WHEELUPMOUSE', 'WHEELDOWNMOUSE'):
            wheel = k.increase
        else:
            wheel = (k.increase, k.decrease)
        speed = speed_text(units, gesture.walk_speed)
        label = iface("Walk Speed ({speed})") if walk.enabled else iface("Fly Speed ({speed})")
        hints.append((wheel, label.format(speed=speed)))
    elif mode == 'LENS':
        hints.append((k.zoom_mode, iface("Mode: {mode}").format(mode=gesture.mode_label)))
        hints.append((k.zoom_target, iface("Target: {target}").format(target=gesture.target_label)))
        hints.extend(((k.lens_precision, "Precision"), (k.lens_snap, "Snap"),
                      (k.compare, "Compare Original"),
                      ('BACK_SPACE', "Delete Digit") if gesture.typed else (k.reset, "Reset Focal Length")))
        if confirm != 'RET' and gesture.typed:
            hints.append(('RET', "Confirm Value"))
    else:
        hints.append((k.pan_fast, "Fast"))
        if gesture.orbit is not None:
            hints.append((k.orbit_precision, "Precision"))
        else:
            hints.extend(((k.pan_slow, "Slow"), (k.plane, "Pan (XY)")))
        hints.append((k.orbit, "Orbit"))
    # Drop unassigned actions and individual keys from grouped movement hints.
    visible = []
    for keys, text in hints:
        if isinstance(keys, tuple):
            keys = tuple(key for key in keys if key)
        if keys:
            visible.append((keys, text))
    return visible


def _status_draw(window, mode, gesture):
    def draw(header, context):
        layout = header.layout
        if context.window == window:
            width = context.region.width / context.preferences.system.ui_scale
            compact = mode in {'LOOK', 'LENS'} and width < 835
            short_walk = mode == 'LOOK' and gesture.walk.enabled and width < 1600
            compact |= short_walk and width < 1440
            compact |= mode == 'LOOK' and width < 1250
            short_lens = mode == 'LENS' and width < 1150
            for keys, text in _hints(mode, gesture, context.scene.unit_settings, compact):
                if short_walk:
                    text = {"Reset View Height": "Reset", "Z Axis Correction": "Level"}.get(text, text)
                    if width < 1280 and text == "View Height":
                        text = "Height"
                    if width < 1320:
                        text = {"Collision: On": "Walls: On", "Collision: Off": "Walls: Off"}.get(text, text)
                if short_lens:
                    text = {'Compare Original': "Compare", 'Reset Focal Length': "Reset"}.get(text, text)
                if compact and not gesture.keys.direct and text == "Confirm":
                    continue
                row = layout.row(align=True)
                for key in (keys if isinstance(keys, tuple) else (keys,)):
                    _key(row, key)
                icon_only = compact and text in {'Move', 'Up/Down'}
                if mode == 'LOOK' and width < 1280:
                    icon_only |= text in {'Confirm', 'Cancel'}
                if not icon_only:
                    row.label(text=text)
        else:
            layout.template_input_status()
        layout.separator_spacer()
        layout.template_reports_banner()
        layout.template_running_jobs()
        layout.separator_spacer()
        layout.template_status_info()
    return draw
