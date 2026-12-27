# SPDX-License-Identifier: GPL-3.0-or-later
import math

from .dolly_zoom import DollyZoom, Frame
from .. import overlay
from ..translations import iface
from ..utils.units import angle_text, lens_text


_DIGITS = 'ZERO ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT NINE'.split()
_LENS_KEYS = {key: str(i) for i, key in enumerate(_DIGITS)}
_LENS_KEYS.update({f'NUMPAD_{i}': str(i) for i in range(10)})
_LENS_KEYS.update({'PERIOD': '.', 'COMMA': '.', 'NUMPAD_PERIOD': '.'})


MODES = (
    ('ZOOM', "Zoom", "Adjust focal length without moving the viewpoint"),
    ('DOLLY', "Dolly Zoom", "Move along the optical axis to preserve the subject's projected scale"),
)
TARGETS = (
    ('SELECTION', "Selection", "Use the selection center, then the visible active object, then the 3D cursor"),
    ('CURSOR', "3D Cursor", "Use the depth of the 3D cursor"),
    ('SURFACE', "Surface", "Pick the center of the viewport or camera frame once, falling back to the 3D cursor"),
)
_TARGET_NAMES = {k: name for k, name, _ in TARGETS}
_TARGET_NAMES['ACTIVE'] = "Active Object"
_TARGET_NAMES['VIEW'] = "View Center"
_SESSION = {}


def reset_mode(self, context):
    _SESSION.pop('mode', None)


def reset_target(self, context):
    _SESSION.pop('target', None)


class _Lens:
    def __init__(self, context, cam, prefs):
        if cam and (cam.data.type != 'PERSP' or not cam.data.is_editable):
            raise ValueError("Focal length requires an editable perspective camera")
        self.cam, self.rv, self.prefs = cam, context.region_data, prefs
        self.target = cam.data if cam else context.space_data
        self.start = self._frame()
        self.raw = self.start.lens
        self.limit = min(1e30, self.target.bl_rna.properties['lens'].hard_max)
        self.speed = prefs.lens_speed if prefs else 1.0
        default = (prefs.camera_lens if cam else prefs.viewport_lens) if prefs else 50.0
        self.default = min(self.limit, default)
        self.preview = self.snap = self.marker = self.dolly = None
        self._selection_cache = {}
        self.typed = ""
        self.horizontal = context.preferences.inputs.view_zoom_axis == 'HORIZONTAL'
        self.half_width = self.raw / abs(self.rv.window_matrix[0][0]) if self.rv.is_perspective else None
        self.mode = _SESSION.get('mode', prefs.zoom_mode if prefs else 'DOLLY')
        self.target_kind = _SESSION.get('target', prefs.dolly_target if prefs else 'SELECTION')
        self.switching = self.deferred_release = False
        self.mode_changed = self.target_changed = False
        self.warning = None
        if self.mode == 'DOLLY':
            try:
                self._activate(context, 'DOLLY')
            except ValueError as exc:
                # Ordinary focal length adjustment is still available.
                self.mode = 'ZOOM'
                self.warning = str(exc)
        self.header(context)

    def _frame(self):
        location = self.cam.location if self.cam else self.rv.view_location
        return Frame(self.target.lens, location.copy(), self.rv.view_distance)

    def _position(self, frame):
        if self.cam:
            if tuple(self.cam.location) != tuple(frame.location):
                self.cam.location = frame.location
        else:
            if tuple(self.rv.view_location) != tuple(frame.location):
                self.rv.view_location = frame.location
            if self.rv.view_distance != frame.distance:
                self.rv.view_distance = frame.distance

    def _apply(self, context, value):
        self.target.lens = value
        if self.dolly:
            self._position(self.dolly.frame(self.target.lens))
        self.header(context)
        return self._frame() != self.start

    def close(self):
        overlay.remove(self.marker)
        self.marker = None

    def _mark(self, context):
        self.close()
        if self.dolly and (not self.prefs or self.prefs.show_zoom_target):
            self.marker = overlay.show_center(context.region, self.dolly.point, self.prefs)

    def _activate(self, context, mode, target=None, resume=None):
        # Compute first, so an unavailable Dolly Zoom leaves ordinary zoom intact.
        dolly = None
        if mode == 'DOLLY':
            dolly = DollyZoom(context, self.cam, self._frame(), target or self.target_kind,
                              self._selection_cache, resume)
            label = iface(_TARGET_NAMES[dolly.target])
            if dolly.active_name:
                name = dolly.active_name
                if len(name) > 32:
                    name = name[:31] + "…"
                label += f" ({name})"
            self._target_text = iface("Target: {target}").format(target=label)
        self.dolly = dolly
        if target:
            self.target_kind = target
        self.raw, self.snap, self.typed = self.target.lens, None, ""
        self._mark(context)
        self.header(context)

    @property
    def mode_label(self):
        return iface("Dolly Zoom" if self.dolly else "Zoom")

    @property
    def target_label(self):
        name = iface(_TARGET_NAMES[self.target_kind])
        if self.dolly and self.dolly.target != self.target_kind:
            name += " → " + iface(_TARGET_NAMES[self.dolly.target])
        return name

    def switch(self, context, pressed):
        if pressed:
            if self.switching or self.preview is not None:
                return
            self.previous = self.dolly
            self._activate(context, 'ZOOM' if self.dolly else 'DOLLY')
            self.switching = True
            self.pending_delta = 0.0
        elif self.switching:
            if self.preview is not None:
                self.deferred_release = True
                return
            self.switching = False
            if self.pending_delta is None:
                self._activate(context, self.mode, resume=self.previous)
            else:
                self.mode = 'DOLLY' if self.dolly else 'ZOOM'
                self.mode_changed = True
            self.previous = None

    def cycle_target(self, context):
        if self.preview is not None:
            return
        order = [key for key, _, _ in TARGETS]
        target = order[(order.index(self.target_kind) + 1) % len(order)]
        if self.dolly:
            self._activate(context, 'DOLLY', target)
        else:
            # Preselect without moving the eye, clearing numeric input or
            # picking a surface until Dolly Zoom is actually entered.
            self.target_kind = target
            if self.switching:
                self.previous = None
        self.target_changed = True

    def confirm(self):
        # Session choices are independent of startup preferences. A held key
        # never commits a temporary mode, even if the mouse is released first.
        if self.preview is None:
            if self.mode_changed:
                _SESSION['mode'] = self.mode
            if self.target_changed:
                _SESSION['target'] = self.target_kind

    def header(self, context):
        lens = self.target.lens
        label = iface("Original Focal Length" if self.preview is not None else "Focal Length")
        units = context.scene.unit_settings
        text = f"{label}: {lens_text(units, lens)}"
        if self.cam:
            text += f" ({angle_text(units, self.target.angle)})"
        elif self.half_width:
            text += f" ({angle_text(units, 2 * math.atan(self.half_width / lens))})"
        if self.typed and self.preview is None:
            text += f"  [{self.typed}]"
        if self.dolly:
            text += " | " + self._target_text
        context.area.header_text_set(text)

    def compare(self, context, pressed):
        if pressed and self.preview is None:
            self.preview = self._frame()
            self.close()
            self.restore()
        elif not pressed and self.preview is not None:
            self.target.lens = self.preview.lens
            self._position(self.preview)
            self.preview = None
            if self.deferred_release:
                self.deferred_release = False
                self.switch(context, False)
            if self.marker is None:
                self._mark(context)
        self.header(context)

    def type_value(self, context, key):
        if key == self.keys.reset and not self.typed:
            self.snap = None
            self.raw = self.default
            return self._apply(context, self.raw)
        if not self.typed:
            self.before_input = self.target.lens
        if key == 'BACK_SPACE':
            self.typed = self.typed[:-1]
        else:
            char = _LENS_KEYS[key]
            if len(self.typed) < 16 and not (char == '.' and '.' in self.typed):
                self.typed += char
        if self.typed in ('', '.'):
            self.raw = self.before_input
        else:
            self.raw = min(self.limit, max(1.0, float(self.typed)))
        self.snap = None
        return self._apply(context, self.raw)

    def move(self, context, event, dx, dy):
        delta = dx if self.horizontal else dy
        if self.typed or not delta:
            return self._frame() != self.start
        if self.switching and self.pending_delta is not None:
            # Discard tap jitter, then include the entire initial drag.
            self.pending_delta += delta
            inputs = context.preferences.inputs
            threshold = inputs.drag_threshold_tablet if event.is_tablet else inputs.drag_threshold_mouse
            if abs(self.pending_delta) < threshold:
                return self._frame() != self.start
            delta, self.pending_delta = self.pending_delta, None
        # As in Dollyoom, keep the unsnapped value between steps on the same grid.
        precision = self.keys.active(self.keys.lens_precision, event)
        digits = (1 if precision else 0) if self.keys.active(self.keys.lens_snap, event) else None
        if self.snap is not None and self.snap != digits:
            self.raw = self.target.lens
        self.snap = digits
        steps = delta * self.speed / (8000.0 if precision else 160.0)
        self.raw = min(self.limit, max(1.0, self.raw * 2.0 ** min(100.0, steps)))
        return self._apply(context, round(self.raw, digits) if digits is not None else self.raw)

    def restore(self):
        self.target.lens = self.start.lens
        self._position(self.start)
