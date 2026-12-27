# SPDX-License-Identifier: GPL-3.0-or-later
"""Ground support, stepping and ballistic motion in world coordinates."""
import math
from mathutils import Vector

from .collision import Body, DebugRays, walkable, _HEADROOM
from .motion import CameraMotion
from .spatial import WalkRays, walk_active

# Alternate staggered inner/outer samples. Only rotate the pattern on a miss.
_GOLDEN = math.pi * (3 - math.sqrt(5))


def _pattern(j):
    radii = (0.98, 0.52) if j % 2 else (0.36, 0.8)
    for i in range(8):
        a = i * math.pi / 4 + j * _GOLDEN
        yield math.cos(a) * radii[i % 2], math.sin(a) * radii[i % 2]


_PATTERNS = tuple(tuple(_pattern(j)) for j in range(32))
_MAX_FALL_SPEED = 55.0
_MIN_REPEAT_INTERVAL = 0.50
DEFAULT_STEP_HEIGHT = 0.605
_SESSION = {}


def get_mode(prefs):
    # Keep the 1.19 stored bool and reflect the last confirmed navigation mode.
    return int(_SESSION.get('enabled', prefs.use_gravity))


def set_mode(prefs, value):
    prefs.use_gravity = bool(value)
    _SESSION.pop('enabled', None)


def reset_collision(self, context):
    _SESSION.pop('collision', None)


def reset_height(self, context):
    _SESSION.pop('height', None)


class Ground:
    def __init__(self, context, prefs):
        self.debug = (DebugRays(context, getattr(prefs, 'compare_rays', False))
                      if getattr(prefs, 'collision_debug', False) else None)
        self.cast = self.debug or WalkRays(context)
        self.radius = prefs.ground_radius
        self.step = prefs.step_height
        self.phase = 0
        self.support = None

    def _down(self, cast, x, y, top, distance):
        # Probe from above the walkable surface. Face winding is immaterial.
        for _ in range(4):
            if distance <= 0:
                break
            hit, point, normal, *_ = cast((x, y, top), (0, 0, -1), distance)
            if not hit:
                break
            if walkable(normal):
                if self.debug:
                    self.debug.support(point, normal)
                return point.z
            distance -= top - point.z + 0.001
            top = point.z - 0.001
        return None

    def floor(self, x, y, top, expected, *, entering=False, sweep=0.0):
        if self.debug:
            self.debug.floor_hit = None
        cast = self.cast
        if isinstance(cast, WalkRays):
            cast = cast.packet(x, y, self.radius, -math.inf, top)
            if cast is None:
                self.support = None
                if self.radius:
                    self.phase = (self.phase + 2) % len(_PATTERNS)
                return None
        center = self._down(cast, x, y, top, 1e8)
        low = expected - max(self.step, sweep) - 0.0001
        if center is not None and (center >= low or not self.radius):
            self.support = (x, y)
            return center
        if not self.radius:
            return center

        # A deep center hit may be the level below a grate. Check the last
        # supporting point before probing both patterns in this same step.
        if self.support:
            sx, sy = self.support
            if math.hypot(sx - x, sy - y) <= self.radius:
                z = self._down(cast, sx, sy, top, top - low)
                if z is not None:
                    return z
            self.support = None
        best = center
        for _ in range(2):
            pattern = _PATTERNS[self.phase]
            self.phase = (self.phase + 1) % len(_PATTERNS)
            for u, v in pattern:
                sx, sy = x + u * self.radius, y + v * self.radius
                z = self._down(cast, sx, sy, top, 1e8 if entering or center is None else top - low)
                if z is None:
                    continue
                if z >= low:
                    self.support = (sx, sy)
                    return z
                if best is None or z > best:
                    best = z
        return best

    def ceiling(self, x, y, eye, rise):
        hit, point, normal, *_ = self.cast((x, y, eye), (0, 0, 1), rise + _HEADROOM)
        if self.debug:
            self.debug.roof = (point, normal) if hit else None
        return max(eye, point.z - _HEADROOM) if hit else None


class Walk:
    """Physical feet, adjustable eye height and camera motion have distinct state."""
    def __init__(self, context, prefs):
        if prefs is None:
            from types import SimpleNamespace
            prefs = SimpleNamespace(ground_radius=0.15, step_height=DEFAULT_STEP_HEIGHT, view_height=1.6,
                                    jump_height=1.25, gravity_strength=24.0,
                                    ground_inertia=100, step_smoothing=0.10, air_control=30,
                                    height_transition=0.2, head_bob=100, landing_impact=100,
                                    use_collision=True, body_radius=0.20)
        self.probe = Ground(context, prefs)
        self.body = Body(self.probe, prefs.body_radius)
        self.collision = _SESSION.get('collision', prefs.use_collision)
        self.default = prefs.view_height
        self.height = _SESSION.get('height', self.default)
        self.level = getattr(prefs, 'ground_level', 0.0) if getattr(prefs, 'use_ground_level', True) else None
        self.on_level = False
        self.enabled = False
        self.gravity = prefs.gravity_strength
        self.jump_speed = math.sqrt(2 * self.gravity * prefs.jump_height)
        self.repeat_jump = False
        self.repeat_delay = 0.0
        self.inertia = 0.06 * prefs.ground_inertia / 100
        self.smoothing = prefs.step_smoothing
        self.transition = prefs.height_transition
        self.control = prefs.air_control / 100
        self.motion = CameraMotion(prefs)
        self.horizontal = Vector()
        self.state = 'GROUND'
        self.virtual = False
        self.velocity = self.grace = self.buffer = self.remaining = 0.0
        self.ease = self.delta = 0.0
        self.launch = None
        self.head_limit = None

    def confirm(self):
        _SESSION.update(enabled=self.enabled, height=self.height, collision=self.collision)

    @property
    def active(self):
        return self.enabled and (self.state == 'AIR' or self.remaining > 0
                                 or (self.state == 'GROUND' and self.repeat_jump and self.jump_speed > 0)
                                 or self.ease > 0 or self.motion.active
                                 or (self.state == 'GROUND' and self.horizontal.length_squared > 0))

    @property
    def eye_height(self):
        current = self.height
        if self.ease:
            t = self.ease / self.transition
            current += self.delta * t * t * (3 - 2 * t)
        return min(current, self.head_limit - self.foot) if self.head_limit is not None else current

    def toggle_collision(self):
        self.collision = not self.collision
        if self.probe.debug:
            self.probe.debug.begin()
        if not self.collision and self.head_limit is not None:
            self.delta = self.eye_height - self.height
            self.head_limit = None
            self.ease = self.transition

    def reset_height(self):
        if self.probe.debug:
            self.probe.debug.begin()
        current = self.eye_height
        self.height = self.default
        if self.collision and self.state == 'GROUND' and self.default > current:
            eye = self.foot + current
            limit = self.probe.ceiling(*self.position, eye, self.default - current)
            if limit is not None:
                self.height = limit - self.foot
        # Keep the same support, including a virtual floor, while changing height.
        self.delta = current - self.height
        self.ease = self.transition if self.delta else 0.0

    def _support(self, floor, *, eye=None):
        """Apply the fallback only after all real support probes have missed."""
        self.virtual = floor is None
        self.on_level = False
        if floor is not None or self.level is None:
            return floor
        # Entry is based on the eye so a low camera can stand up. After that,
        # crossing the plane from below during a jump must not create a ledge.
        if eye is not None:
            self.on_level = eye >= self.level
        else:
            self.on_level = (self.foot >= self.level
                             and (self.launch is None or self.launch >= self.level))
        return self.level if self.on_level else None

    def toggle(self, x, y, eye, *, feedback=True, momentum=None):
        self.enabled = not self.enabled
        walk_active(self, self.enabled)
        if self.probe.debug:
            self.probe.debug.begin()
        self.velocity = self.grace = self.buffer = self.remaining = 0.0
        self.repeat_jump = False
        self.repeat_delay = 0.0
        self.ease = 0.0
        self.horizontal.zero()
        self.motion.reset()
        self.launch = self.probe.support = None
        if not self.enabled:
            return
        self.position = (x, y)
        self.head_limit = None
        self.foot = self.visual = eye - self.height
        floor = self.probe.floor(x, y, eye, self.foot, entering=True)
        floor = self._support(floor, eye=eye)
        if floor is None:
            floor = self.foot
        if momentum is not None:
            self.horizontal.xy = momentum.xy
            self.velocity = max(-_MAX_FALL_SPEED, momentum.z)
        if floor < self.foot - 0.00001 or (self.velocity > 0 and floor <= self.foot + 0.00001):
            self.state = 'AIR'
            if self.velocity > 0:
                self.launch = self.foot
        else:
            self.velocity = 0.0
            self.delta = self.foot - floor
            self.foot = self.visual = floor
            self.state = 'GROUND'
            if self.delta < -0.00001:
                self.ease = self.transition
                if self.collision:
                    # Keep the chosen height when standing up under a low roof.
                    self.head_limit = self.probe.ceiling(x, y, eye, -self.delta)
            elif feedback:
                self.motion.land()

    def steer(self, target, dt, brake=False):
        if self.state == 'GROUND' and self.inertia:
            # Three time constants to reach 95% of the target. Brake faster
            # on intentional reversal than on an unassisted coast.
            tau = self.inertia * (0.45 if brake or self.horizontal.dot(target) < 0 else 1.0)
            self.horizontal = self.horizontal.lerp(target, -math.expm1(-dt / tau))
            if not target.length_squared and self.horizontal.length_squared < 1e-6:
                self.horizontal.zero()
        elif self.state != 'AIR':
            self.horizontal = target.copy()
        elif not target.length_squared:
            # Retain 90% every tenth of a second, independent of timer rate.
            self.horizontal *= 0.9 ** (10 * dt)
        elif self.control:
            speed = max(self.horizontal.length, target.length)
            desired = target.normalized() * speed
            self.horizontal = self.horizontal.lerp(desired, 1 - (1 - self.control) ** (12 * dt))
        return self.horizontal

    def travel(self, x, y, target, dt, brake=False):
        if self.probe.debug:
            self.probe.debug.begin()
        velocity = self.steer(target, dt, brake)
        if velocity.length_squared and isinstance(self.probe.cast, WalkRays):
            self.probe.cast.prefetch(x, y, self.foot, self.eye_height, velocity)
        if not self.collision or not velocity.length_squared:
            return velocity * dt
        return self.body.move(x, y, self.foot, self.eye_height, self.state == 'AIR', velocity, dt)

    def jump(self):
        if not self.jump_speed:
            return
        if self.state == 'GROUND' or self.grace > 0:
            # Step smoothing must never lower the physical launch point.
            self.launch = self.foot
            self.velocity = self.jump_speed
            self.repeat_delay = _MIN_REPEAT_INTERVAL
            self.grace = self.buffer = 0.0
            self.state = 'AIR'
            self.motion.reset()
        elif self.state == 'AIR' and self.velocity < 0:
            self.buffer = 0.1

    def _land(self, floor, smooth):
        if not smooth:
            self.motion.land(-self.velocity)
        # Local mesh and scene casts may round the same flat surface a few
        # ULPs apart. Do not restart an in-progress step for that noise.
        if not smooth or abs(floor - self.foot) > 1e-6:
            self.remaining = self.smoothing if smooth else 0.0
        self.foot = floor
        self.state = 'GROUND'
        self.velocity = self.grace = 0.0
        self.launch = None
        if not self.remaining:
            self.visual = floor
        if self.buffer > 0:
            self.jump()

    def _fall_delta(self, dt):
        accelerated = min(dt, (self.velocity + _MAX_FALL_SPEED) / self.gravity)
        return ((self.velocity - 0.5 * self.gravity * accelerated) * accelerated
                - _MAX_FALL_SPEED * (dt - accelerated))

    def _air(self, x, y, dt, floor):
        old = self.foot
        z = old + self._fall_delta(dt)
        self.velocity = max(-_MAX_FALL_SPEED, self.velocity - self.gravity * dt)
        if z > old:
            ceiling = self.probe.ceiling(x, y, old + self.eye_height, z - old)
            if ceiling is not None:
                z = ceiling - self.eye_height
                self.velocity = 0.0
        # Below the fallback plane (or with it disabled), preserve the
        # original void behavior. Never raise the feet to catch a fall.
        if floor is None:
            floor = old if self.launch is None else min(old, self.launch)
        if z <= floor:
            self._land(floor, False)
            return
        self.visual += z - old
        self.foot = z

    def step(self, x, y, dt, moving, height_delta):
        self.grace = max(0.0, self.grace - dt)
        self.buffer = max(0.0, self.buffer - dt)
        self.repeat_delay = max(0.0, self.repeat_delay - dt)
        if self.head_limit is not None and moving:
            current = self.eye_height
            self.head_limit = self.probe.ceiling(x, y, self.foot + current, max(0, self.height - current))
            if self.head_limit is None:
                self.delta = current - self.height
                self.ease = self.transition
        if height_delta:
            if self.collision and height_delta > 0:
                eye = self.foot + self.eye_height
                limit = self.probe.ceiling(x, y, eye, height_delta)
                if limit is not None:
                    height_delta = limit - eye
            self.height = max(0.01, self.eye_height + height_delta)
            self.head_limit = None
            self.ease = 0.0
        self.ease = max(0.0, self.ease - dt)
        # Do not start above the eyes and pick up the underside of a low
        # ceiling when the user has lowered View Height below step height.
        step = min(self.probe.step + 0.0001, self.eye_height)
        airborne = self.state == 'AIR'
        if airborne or moving:
            support = self.probe.support
            debug = self.probe.debug
            if debug:
                previous_hit = debug.floor_hit
            dz = self._fall_delta(dt) if airborne else 0.0
            # Cover the vertical sweep plus an uphill step at the new XY.
            # Cap the ray origin relative to feet, so tall views ignore upper floors.
            top = self.foot + max(0.0, dz) + (step if moving else 0.0001)
            floor = self.probe.floor(x, y, top, self.foot, sweep=max(0.0, -dz))
            # The lateral sweep only covered the old eye height. Check the
            # additional rise before committing a step or landing uphill.
            if (moving and self.collision and floor is not None
                    and floor > self.foot + max(0.0, dz) + 1e-6
                    and self.probe.ceiling(x, y, self.foot + self.eye_height,
                                           floor - self.foot) is not None):
                x, y = self.position
                self.horizontal.zero()
                self.probe.support = support
                if debug:
                    debug.floor_hit = previous_hit
                moving = False
                if airborne:
                    floor = self.probe.floor(x, y, self.foot + max(0.0, dz) + 0.0001,
                                             self.foot, sweep=max(0.0, -dz))
        self.position = (x, y)
        if airborne or moving:
            floor = self._support(floor)
        if airborne:
            self._air(x, y, dt, floor)
        elif moving:
            if floor is None:
                # Continue at the last supported height without a new landing.
                floor = self.foot
            if floor >= self.foot - step:
                self._land(floor, True)
            else:
                self.grace = 0.1
                self.state = 'AIR'
                self.motion.reset()
                self._air(x, y, dt, floor)
        # Only throttle automatic hops. A fresh press still jumps immediately.
        if self.state == 'GROUND' and self.repeat_jump and self.repeat_delay <= 1e-8:
            self.jump()
        if self.remaining > 0:
            self.visual += (self.foot - self.visual) * min(1.0, dt / self.remaining)
            self.remaining = max(0.0, self.remaining - dt)
        # At miniature eye heights the smoothing lag can exceed the entire
        # distance to the floor. Bound it without moving the physical feet.
        height = self.eye_height
        self.visual = max(self.visual, self.foot - max(0.0, height - 0.02) * 0.5)
        return self.visual + height
