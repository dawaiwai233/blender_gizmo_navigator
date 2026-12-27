# SPDX-License-Identifier: GPL-3.0-or-later
import math
from time import perf_counter
from mathutils import Quaternion, Vector

from . import gravity
from .orientation import Orientation
from .motion import SprintView
from ..translations import iface
from ..utils.units import angle_text, height_text
from ..utils.projection import _look_projection_scale, _world_to_location, set_view_center
from ..utils.rotation import _trackball_delta, _turntable_up


_DOUBLE_TAP = 0.25
_HOLD = 0.10
_MAX_PITCH = math.radians(89.9)
_FORWARD = Vector((0, 0, -1))
_MOVE_KEYS = frozenset("WASDEQ")
_WHEEL = {'WHEELUPMOUSE': 1, 'WHEELDOWNMOUSE': -1}
# Walk's g_walk is private to Blender. Keep our wheel setting for this session.
_walk_settings = None
_wheel_steps = 0


def reset_speed():
    global _walk_settings, _wheel_steps
    _walk_settings = None
    _wheel_steps = 0


class _Look(Orientation):
    def __init__(self, context, cam, prefs):
        super().__init__(context, cam)
        rv = self.rv
        if cam:
            self.location = cam.location.copy()
            self.eye = cam.matrix_world.translation.copy()
            self.to_parent = _world_to_location(cam) if not any(cam.lock_location) else None
        else:
            self.offset = Vector((0, 0, rv.view_distance))
            self.eye = self.start + self.rotation @ self.offset
        inputs = context.preferences.inputs
        region = context.region
        speed = prefs.look_speed if prefs else 1.0
        self.heading = self.world
        self.current = self.rotation
        method = prefs.look_method if prefs else 'TURNTABLE'
        self.trackball = (inputs.view_rotate_method if method == 'FOLLOW' else method) == 'TRACKBALL'
        self.roll_rate = (inputs.view_rotate_sensitivity_turntable * speed
                          / context.preferences.system.ui_scale)
        if self.trackball:
            self.size = max(1, min(region.width, region.height) - 1)
            self.rate = inputs.view_rotate_sensitivity_trackball * speed
        else:
            self.rate = self.roll_rate
        # Roll rotates the image in its own plane, independent of magnification.
        self.rate *= _look_projection_scale(rv, region)
        if prefs and prefs.invert_roll:
            self.roll_rate *= -1.0
        self.rolling = False
        self.roll_delta = 0.0
        self.last_header = None
        self._rebase()
        self.held = set()
        self.offset_world = [0.0, 0.0, 0.0]
        self.timer = None
        self.pending_x = self.pending_y = self.pending_snap = 0.0
        self.last_time = perf_counter()
        self.base_speed = prefs.walk_speed if prefs else 4.0
        self.boost = prefs.speed_factor if prefs else 2.0
        self.flight_velocity = Vector()
        self.flight_inertia = 0.06 * (prefs.flight_inertia if prefs else 50) / 100
        self.jump_down = False
        self.fly_up_at = None
        self.sprint_view = SprintView(context, cam, prefs)
        self.jump_press = None
        self.multiplier = 1.0
        self.sprinting = set()
        self.last_press = {}
        self.effect = Vector()
        self.flat = None
        self.walk = gravity.Walk(context, prefs)
        self.locked = bool(cam and self.to_parent is None)
        walking = prefs.navigation_mode == 'WALK' if prefs else gravity._SESSION.get('enabled', False)
        if walking and not self.locked:
            self.walk.toggle(*self.eye, feedback=False)
            if self.walk.state == 'GROUND' and not self.walk.ease:
                self.offset_world[2] = self.walk.visual + self.walk.height - self.eye.z
                if abs(self.offset_world[2]) > 1e-5:
                    self._write_position()
                else:
                    self.offset_world[2] = 0.0
        global _walk_settings, _wheel_steps
        if _walk_settings != self.base_speed:
            _walk_settings = self.base_speed
            _wheel_steps = 0

    @property
    def walk_speed(self):
        return self.base_speed * 1.1 ** _wheel_steps * self.multiplier

    def set_speed_modifier(self, event):
        fast = self.keys.active(self.keys.fast, event)
        slow = self.keys.active(self.keys.slow, event)
        if slow:
            self.sprinting.clear()
        self.multiplier = self.boost if fast or self.sprinting else 1.0 / self.boost if slow else 1.0

    def stop_timer(self, context):
        if self.timer is not None:
            context.window_manager.event_timer_remove(self.timer)
            self.timer = None

    def _active(self):
        return (self.held or self.walk.active or self.flight_velocity.length_squared
                or self.fly_up_at is not None
                or self.sprint_view.level)

    def sync_timer(self, context):
        if self._active():
            if self.timer is None:
                self.last_time = perf_counter()
                self.timer = context.window_manager.event_timer_add(0.01, window=context.window)
                self.timer_time = self.timer.time_duration
        else:
            self.stop_timer(context)

    def timer_ready(self):
        # Python TIMER events do not identify their owner. Consume each
        # advance of our own timer once, even when other timers are running.
        if self.timer is None or self.timer.time_duration == self.timer_time:
            return False
        self.timer_time = self.timer.time_duration
        return True

    def input(self, context, event, key):
        global _wheel_steps
        pressed = event.value == 'PRESS'
        if key in _WHEEL:
            if pressed:
                _wheel_steps = max(-200, min(200, _wheel_steps + _WHEEL[key]))
        elif key in _MOVE_KEYS:
            if pressed:
                if key in "WASD" and key not in self.held:
                    now = perf_counter()
                    if now - self.last_press.get(key, -1.0) <= _DOUBLE_TAP:
                        self.sprinting.add(key)
                        self.last_press.pop(key)
                    else:
                        self.last_press[key] = now
                self.held.add(key)
            else:
                self.sprinting.discard(key)
                self.held.discard(key)
        self.sync_timer(context)

    def release_jump(self, context):
        self.jump_down = False
        self.fly_up_at = None
        self.walk.repeat_jump = False
        self.sync_timer(context)

    def action(self, context, key):
        toggle = key == self.keys.gravity
        if key == self.keys.jump:
            if self.jump_down:
                return
            self.jump_down = True
            now = perf_counter()
            toggle = self.jump_press is not None and now - self.jump_press <= _DOUBLE_TAP
            self.jump_press = now
            if not toggle:
                if self.walk.enabled:
                    # Jump on the first press. A second tap takes over in midair.
                    self.walk.repeat_jump = True
                    self.walk.jump()
                    if self.walk.state == 'AIR' and self.effect.length_squared:
                        self.effect.zero()
                        self._write_position()
                else:
                    self.fly_up_at = now + _HOLD
        if toggle:
            self.jump_press = None
            # These are logical actions after keymap resolution. Key repeats
            # are filtered by the operator, so only a fresh press re-arms them.
            self.held.difference_update(('E', 'Q'))
            self.fly_up_at = (self.last_time + _HOLD
                              if key == self.keys.jump and self.walk.enabled else None)
            # Transfer physical world velocity, excluding sway, height edits
            # and step smoothing. Arrest fast falls when entering flight.
            if self.walk.enabled:
                self.flight_velocity = self.walk.horizontal.copy()
                self.flight_velocity.z = max(-4.0, self.walk.velocity)
            self.walk.toggle(*(self.eye + Vector(self.offset_world)),
                             feedback=key == self.keys.gravity, momentum=self.flight_velocity)
            if self.walk.enabled:
                self.flight_velocity.zero()
            self._rebase()
            self.effect.zero()
            if self.walk.enabled:
                self.offset_world[2] = self.walk.visual + self.walk.eye_height - self.eye.z
            self._write_position()
        elif self.walk.enabled:
            if key == self.keys.collision:
                self.walk.toggle_collision()
                self.offset_world[2] = self.walk.visual + self.walk.eye_height - self.eye.z
                self._write_position()
            elif key == self.keys.height_reset:
                self.walk.reset_height()
                self.offset_world[2] = self.walk.visual + self.walk.eye_height - self.eye.z
                self._write_position()
        self.sync_timer(context)

    def _horizontal(self, right, back):
        ahead = self.heading @ Vector((0, 0, -1))
        ahead.z = 0
        if ahead.length_squared > 1e-6:
            self.flat = ahead.normalized()
        elif self.flat is None:
            self.flat = self.heading @ Vector((0, 1, 0))
            self.flat.z = 0
            self.flat.normalize()
        side = Vector((self.flat.y, -self.flat.x, 0))
        return (side * right - self.flat * back).normalized()

    def _run_factor(self, speed):
        # Wheel changes set the walking baseline. Only the extra speed from
        # sprinting contributes to FOV, including momentum during a jump.
        coasting = self.walk.enabled and self.walk.state == 'AIR' and self.sprint_view.level
        if self.boost <= 1 or (self.multiplier <= 1 and not coasting):
            return 0.0
        base = self.walk_speed / self.multiplier
        return min(1.0, max(0.0, (speed / base - 1.0) / (self.boost - 1.0)))

    def _fly(self, direction, up, duration, brake):
        if duration <= 0:
            return
        target = direction.copy()
        target.z += up
        target.normalize()
        target *= self.walk_speed
        velocity = self.flight_velocity
        if self.flight_inertia:
            # Integrate the exponential exactly so stopping distance doesn't
            # vary with frame rate or the split at the Space hold threshold.
            tau = self.flight_inertia * (0.45 if brake or velocity.dot(target) < 0 else 1.0)
            blend = -math.expm1(-duration / tau)
            delta = velocity * (tau * blend) + target * (duration - tau * blend)
            self.flight_velocity = velocity.lerp(target, blend)
            if not target.length_squared and self.flight_velocity.length_squared < 1e-6:
                self.flight_velocity.zero()
        else:
            self.flight_velocity = target
            delta = target * duration
        for i, component in enumerate(delta):
            self.offset_world[i] += component

    def advance(self, context):
        now = perf_counter()
        elapsed = now - self.last_time
        self.last_time = now
        # Resolve the accumulated turn before steering. Publish only the
        # complete pose, including on key transitions and final confirmation.
        turned = bool(self.pending_x or self.pending_y)
        if turned:
            self._turn(self.pending_x, self.pending_y, self.pending_snap)
            self.pending_x = self.pending_y = 0.0
        if elapsed <= 0 or not self._active():
            self.walk.grace = max(0, self.walk.grace - max(0, elapsed))
            self._commit_pose(turned, False)
            return turned
        keys = self.held
        right = ('D' in keys) - ('A' in keys)
        back = ('S' in keys) - ('W' in keys)
        up = ('E' in keys) - ('Q' in keys)
        brake = ('W' in keys and 'S' in keys) or ('A' in keys and 'D' in keys)
        before = tuple(self.offset_world)
        run = 0.0
        if self.walk.enabled:
            walk = self.walk
            old_effect = self.effect
            seconds = min(elapsed, 0.15)
            target = self._horizontal(right, back) * self.walk_speed
            # Subdivide on actual speed, including a sprint after key release.
            speed = max(walk.horizontal.length, target.length)
            count = min(32, max(1, math.ceil(seconds / 0.016), math.ceil(speed * seconds / 0.08)))
            dt = seconds / count
            for _ in range(count):
                stride = walk.travel(self.eye.x + self.offset_world[0], self.eye.y + self.offset_world[1],
                                     target, dt, brake)
                x = self.eye.x + self.offset_world[0] + stride.x
                y = self.eye.y + self.offset_world[1] + stride.y
                z = walk.step(x, y, dt, bool(stride.length_squared), up * self.walk_speed * dt)
                # A higher floor can invalidate the stride after the wall sweep.
                if walk.position == (x, y):
                    self.offset_world[0] += stride.x
                    self.offset_world[1] += stride.y
                else:
                    stride.zero()
                self.offset_world[2] = z - self.eye.z
                actual_speed = stride.length / dt
                run = self._run_factor(actual_speed)
                if walk.state == 'GROUND':
                    walk.motion.advance(dt, actual_speed, run)
            # Fade both sway and impact before they can put the floor inside
            # the near clipping plane. Keep the 1 cm view completely steady.
            scale = min(1.0, max(0.0, (walk.eye_height - 0.02) / 0.48))
            side = walk.motion.side * scale
            self.effect = Vector((self.flat.y * side, -self.flat.x * side, walk.motion.vertical * scale))
        else:
            direction = self.heading @ Vector((right, 0, back))
            brake = brake or ('E' in keys and 'Q' in keys)
            rising = 0.0
            if self.fly_up_at is not None and 'E' not in keys:
                # Split the first frame at the hold threshold. Holding Move Up
                # and Jump together never doubles the vertical component.
                rising = min(elapsed, max(0.0, now - self.fly_up_at))
            self._fly(direction, up, elapsed - rising, brake)
            self._fly(direction, up + 1, rising, brake)
            run = self._run_factor(self.flight_velocity.length)
        # Keep sprint speed and head bob in every direction. Only forward
        # input (including diagonals) widens the lens in Walk and Fly.
        fov_run = run if back < 0 else 0.0
        projection_changed = self.sprint_view.update(
            min(elapsed, 0.15), fov_run, self.walk_speed / self.multiplier, self.walk.enabled)
        self.sync_timer(context)
        moved = tuple(self.offset_world) != before or (self.walk.enabled and old_effect != self.effect)
        self._commit_pose(turned, moved)
        return turned or moved or projection_changed

    def confirm(self):
        self.sprint_view.restore()
        if self.effect.length_squared:
            self.effect.zero()
            self._write_position()
        self.walk.confirm()

    def _write_position(self):
        if self.cam:
            self.cam.location = self.location + self.to_parent @ (Vector(self.offset_world) + self.effect)
        else:
            self._position_view()

    def _position_view(self):
        base = (self.start if self.current is self.rotation
                else self.eye - self.rv.view_rotation @ self.offset)
        set_view_center(self.rv, base + Vector(self.offset_world) + self.effect)

    def _tilt(self):
        up = self.heading.inverted() @ Vector((0, 0, 1))
        return math.atan2(up.x, up.y) if math.hypot(up.x, up.y) >= 1e-6 else None

    def update_header(self, context):
        units = context.scene.unit_settings
        tilt = self._tilt()
        def angle(value):
            return angle_text(units, value if abs(value) > 1e-6 else 0.0)
        value = angle(tilt) if tilt is not None else "—"
        text = f"{iface('Tilt')}: {value}"
        if self.walk.enabled:
            text = f"{iface('View Height')}: {height_text(units, self.walk.height)} | {text}"
        mode = iface("Walk") if self.walk.enabled else iface("Fly")
        text = f"{mode} | {text}"
        if self.rolling:
            text += f" | {iface('Roll')}: {angle(self.roll_delta)}"
        if self.last_header != text:
            context.area.header_text_set(text)
            self.last_header = text

    def _rebase(self):
        # Keep the original press pose for Esc. Each segment has its own drag origin.
        self.base = self.current
        self.x = self.y = 0.0
        if not self.trackball:
            self.up = _turntable_up(self.heading)
            self.level = abs(self._tilt() or 0.0) < 1e-5
            self.pitch = math.atan2(-self.up.z, self.up.y)

        if self.rolling:
            self.roll_origin = self.roll_delta
            self.roll_start = self._tilt() or 0.0
            self.roll_step = 0.0

    def set_roll(self, enabled):
        if self.rolling == enabled:
            return
        self.rolling = enabled
        self.roll_delta = 0.0
        self._rebase()

    def _snap_step(self, context, event):
        if not self.keys.active(self.keys.roll_snap, event):
            return 0.0
        tools = context.scene.tool_settings
        if self.keys.active(self.keys.precise, event):
            return tools.snap_angle_increment_3d_precision
        return tools.snap_angle_increment_3d

    def _roll(self, dx, step):
        if self.roll_step and step != self.roll_step:
            # Leave the grid from the displayed pose, without a release jump.
            self._rebase()
        self.roll_step = step
        self.x += dx
        angle = self.roll_start - self.x * self.roll_rate
        if step > 0:
            angle = round(angle / step) * step
        delta = angle - self.roll_start
        q = self.base if abs(delta) < 1e-7 else self.base @ Quaternion((0, 0, 1), delta)
        self._set_heading(q)
        self.roll_delta = self.roll_origin + delta

    def correct_z(self):
        # Align screen Y with world Z projected onto the image plane. At the
        # poles there is no horizon, so leave the current orientation intact.
        up = self.heading.inverted() @ Vector((0, 0, 1))
        if math.hypot(up.x, up.y) < 1e-6:
            return False
        angle = -math.atan2(up.x, up.y)
        changed = abs(angle) > 1e-6
        if changed:
            self._set_heading(self.current @ Quaternion((0, 0, 1), angle))
            self._commit_pose(True, False)
            if self.rolling:
                self.roll_delta += angle
        self._rebase()
        # The corrected frame's turntable up is world Z, even mid-drag.
        if not self.trackball:
            self.up = self.heading.inverted() @ Vector((0, 0, 1))
            self.level = True
        return changed

    def move(self, context, event, dx, dy):
        factor = 0.1 if self.keys.active(self.keys.precise, event) else 1.0
        snap = self._snap_step(context, event) if self.rolling else 0.0
        if self.timer is not None and (dx or dy):
            # Capture modifiers at input time. No redraw until advance().
            self.pending_x += dx * factor
            self.pending_y += dy * factor
            self.pending_snap = snap
            return None
        # Stationary look and zero-delta roll snap changes remain immediate.
        self._turn(dx * factor, dy * factor, snap)
        self._commit_pose(True, False)
        return self.current is not self.rotation or any(self.offset_world)

    def _turn(self, dx, dy, snap):
        if self.rolling:
            self._roll(dx, snap)
        elif not self.walk.enabled:
            self._set_heading(self._candidate(dx, dy))
        elif not self.rate:
            return
        elif not self.trackball and self.level:
            # Clamp the accumulator as well as the pose for immediate reversal.
            new_pitch = self.pitch + (self.y + dy) * self.rate
            limit = max(-_MAX_PITCH, min(_MAX_PITCH, new_pitch))
            self.y = (limit - self.pitch) / self.rate
            self._set_heading(self._candidate(dx, 0))
        else:
            # Roll and Trackball retain screen-relative input. Limit only a
            # crossing of a world pole, including fast drags between events.
            rate = 4 * self.rate / self.size if self.trackball else self.rate
            steps = min(64, max(1, math.ceil(math.hypot(dx, dy) * rate / 0.35)))
            for _ in range(steps):
                q = self._candidate(dx / steps, dy / steps)
                self._guard_poles(q)

    def _candidate(self, dx, dy):
        self.x += dx
        self.y += dy
        if not (self.x or self.y):
            q = self.base
        elif self.trackball:
            q = self.base @ _trackball_delta(self.x, self.y, self.size, self.rate)
        else:
            # Rebuild from the segment's start so closed paths cannot accumulate roll.
            q = (self.base @ Quaternion(self.up, -self.x * self.rate)
                 @ Quaternion((1, 0, 0), self.y * self.rate))
        return q

    def _guard_poles(self, q):
        frame = self.world @ self.rotation.inverted()
        new = (frame @ q) @ _FORWARD
        if abs(new.z) < 0.85:
            self._set_heading(q)
            return
        old = self.heading @ _FORWARD
        a, b = old.xy, new.xy
        span = b - a
        r = math.cos(_MAX_PITCH)
        t = max(0.0, min(1.0, -a.dot(span) / max(1e-16, span.length_squared)))
        if b.length >= r and (t == 0 or (a + t * span).length >= r):
            self._set_heading(q)
            return
        # Stay on the incoming side of the pole. Apply the smallest world
        # correction, leaving roll free and discarding excess mouse travel.
        flat = a if a.length > 1e-6 else b
        if flat.length > 1e-8:
            flat.normalize()
            end = Vector((flat.x * r, flat.y * r, math.copysign(math.sin(_MAX_PITCH), new.z)))
            axis = new.cross(end)
            if axis.length > 1e-8:
                fix = Quaternion(axis, math.atan2(axis.length, new.dot(end)))
                q = (frame.inverted() @ fix @ frame @ q).normalized()
        self._set_heading(q)
        # Keep the tilted turntable axis fixed in space. Recomputing it
        # close to vertical would turn horizontal movement into roll.
        if not self.trackball:
            self.up = (q.inverted() @ (self.base @ self.up)).normalized()
        self.base = self.current
        self.x = self.y = 0.0

    def _set_heading(self, q):
        self.current = q
        self.heading = (self.world if q is self.rotation else
                        (self.world @ self.rotation.inverted() @ q).normalized())

    def _commit_pose(self, turned, moved):
        if turned:
            if self.current is self.rotation:
                self._restore_orientation()
            else:
                self._write_orientation(self.current)
        if moved or (turned and not self.cam):
            self._write_position()

    def restore(self):
        self.sprint_view.restore()
        self._restore_orientation()
        if not self.cam:
            self.rv.view_location = self.start
        elif any(self.offset_world) or self.effect.length_squared:
            self.cam.location = self.location
