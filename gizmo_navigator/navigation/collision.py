# SPDX-License-Identifier: GPL-3.0-or-later
"""Short horizontal sweeps against the evaluated scene, active only in Gravity."""
import math
from time import perf_counter
from mathutils import Vector
from .metrics import stats
from .spatial import WalkRays


_SKIN = 0.001
_HEADROOM = 0.02
_FLOOR_Z = math.cos(math.radians(70.5))


def walkable(normal):
    """Classify by inclination, even on reversed or mirrored geometry."""
    return abs(normal.z) >= _FLOOR_Z


class DebugRays(WalkRays):
    """Observe actual queries, including short-circuited packets and native fallback."""
    profile = stats

    def __init__(self, context, compare=False):
        super().__init__(context)
        self.compare = compare
        self.event_ms = 0.0
        self.floor_hit = None
        self.walls = []
        self.begin()

    def begin(self):
        # A blocked stride may reuse the previous support without a new floor probe.
        self.walls.clear()
        self.roof = None
        self.rays = self.native = 0

    def support(self, point, normal):
        # Ground.floor chooses the highest walkable sample it has visited.
        if self.floor_hit is None or point.z > self.floor_hit[0].z:
            self.floor_hit = point, normal if normal.z >= 0 else -normal

    def _current(self, graph):
        index = super()._current(graph)
        self.ready = perf_counter()
        return index

    def packet(self, *args):
        cast = super().packet(*args)
        if cast is not self:
            stats.record("Packet", "Empty" if cast is None else "", self.ready)
        return cast

    def _native(self, graph, origin, direction, distance):
        start = perf_counter()
        result = super()._native(graph, origin, direction, distance)
        self.native += 1
        self.rays += 1
        action, detail = self.index_event
        reason = detail if action in {"Deferred", "Native"} else "Ray fallback"
        stats.record("Native ray", reason, start)
        return result

    def _query(self, index, graph, boxes, resolved, origin, direction, distance):
        start = perf_counter()
        result = super()._query(index, graph, boxes, resolved, origin, direction, distance)
        if len(result) == 6:
            return result  # Already counted by _native.
        self.rays += 1
        stats.record("Indexed ray", "", start)
        if self.compare and start >= stats.next_check:
            # Bypass our counters. A diagnostic query must never change the
            # returned contact, or count as a navigation fallback.
            sample = perf_counter()
            stats.next_check = sample + 0.25
            try:
                reference = super()._native(graph, origin, direction, distance)
                stats.compare(origin, direction, distance, result, reference)
            except (RuntimeError, ValueError, ReferenceError, OverflowError, KeyError):
                stats.errors += 1
            stats.record("Reference ray", "", sample)
        return result


class Body:
    def __init__(self, ground, radius):
        self.ground = ground
        self.radius = radius
        self.debug = getattr(ground, 'debug', None)

    def _contact(self, x, y, bottom, top, delta):
        """First blocking plane across the stride, with clearance at grazing angles."""
        length = delta.length
        direction = delta / length
        side = Vector((-direction.y, direction.x, 0))
        radius = self.radius
        # Sample the center and shoulders. A full-length ray keeps thin walls
        # detectable even if both ends of the stride lie outside the wall.
        offsets = (0, radius * 0.94, -radius * 0.94) if radius else (0,)
        levels = min(6, math.ceil((top - bottom) / 0.48))
        spacing = (top - bottom) / max(1, levels)
        travel = length
        plane = None
        cast = self.ground.cast
        if isinstance(cast, WalkRays):
            # Enclose all parallel rays including the two shoulder offsets.
            extent = math.hypot(length + radius + _SKIN, radius * 0.94)
            cast = cast.packet(x, y, extent, bottom, top)
            if cast is None:
                return 1.0, None
        for offset in offsets:
            origin = Vector((x, y, bottom)) + side * offset
            reach = travel + radius + _SKIN
            for i in range(levels + 1):
                origin.z = bottom + spacing * i
                hit, point, normal, *_ = cast(origin, direction, reach)
                if not hit or walkable(normal):
                    continue
                normal.z = 0
                normal.normalize()
                approach = -normal.dot(direction)
                if abs(approach) < 1e-5:
                    continue
                if approach < 0:
                    normal.negate()
                    approach = -approach
                gap = (x - point.x) * normal.x + (y - point.y) * normal.y
                if gap < -_SKIN:
                    continue
                distance = (gap - radius - _SKIN) / approach
                if distance < travel:
                    travel, plane = max(0.0, distance), normal
                    if self.debug:
                        self.contact = point
                    if not travel:
                        return 0.0, plane
        return travel / length, plane

    def move(self, x, y, foot, height, airborne, velocity, dt):
        """Move to contact and slide the remainder. Clip momentum on impact too."""
        delta = velocity * dt
        bottom = foot + (_SKIN if airborne else self.ground.step + _SKIN)
        top = max(bottom, foot + height + _HEADROOM)
        moved = Vector()
        for _ in range(2):
            if delta.length_squared < 1e-18:
                break
            fraction, normal = self._contact(x + moved.x, y + moved.y, bottom, top, delta)
            moved += delta * fraction
            if normal is None:
                break
            if self.debug:
                self.debug.walls.append((self.contact, normal))
            velocity -= normal * normal.dot(velocity)
            delta = velocity * (dt * (1 - fraction))
        # A thin lintel or a single-sided ceiling can fall entirely between
        # horizontal samples. Check newly occupied headroom at the endpoint.
        # Allow escape if the camera started inside the obstruction.
        low = foot + self.ground.step + _SKIN
        if moved.length_squared and top > low:
            cast = self.ground.cast

            def blocked(px, py):
                return cast((px, py, low), (0, 0, 1), top - low)

            ahead = blocked(x + moved.x, y + moved.y)
            if ahead[0] and not blocked(x, y)[0]:
                if self.debug:
                    # The upward ray also catches thin obstacles between
                    # horizontal samples. A torso hit blocks lateral travel.
                    contact = ahead[1], ahead[2]
                    if ahead[1].z < foot + height:
                        self.debug.walls.append(contact)
                    else:
                        self.debug.roof = contact
                moved.zero()
                velocity.zero()
        return moved
