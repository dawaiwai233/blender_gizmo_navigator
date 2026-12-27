# SPDX-License-Identifier: GPL-3.0-or-later
"""Short-lived view offsets, never fed back into ground probes or saved poses."""
import math


class CameraMotion:
    def __init__(self, prefs):
        self.bob = prefs.head_bob / 100
        self.impact = prefs.landing_impact / 100
        self.reset()

    def reset(self):
        self.phase = self.weight = self.pulse = self.depth = 0.0
        self.side = self.vertical = 0.0

    @property
    def active(self):
        return self.weight > 0 or self.pulse > 0

    def land(self, speed=None):
        if not self.impact:
            return
        # An explicit Gravity toggle gets a small settling motion. Ordinary
        # ground following (including steps) never calls land().
        if speed is not None and speed < 1.0:
            return
        depth = 0.035 if speed is None else 0.023 + 0.00375 * speed
        self.depth = min(0.12, depth * self.impact)
        self.pulse = 0.26

    def advance(self, dt, speed, run):
        target = self.bob * min(1.0, speed / 3.0) * (1 + run)
        self.weight += max(-dt * 18, min(dt * 14, target - self.weight))
        if self.weight > 0:
            # Advance by actual travel distance after collision response.
            # Longer running steps keep footfall frequency within bounds.
            steps = min(3.2 * dt, speed * dt / (1.65 + 0.85 * run))
            self.phase = (self.phase + math.pi * steps) % math.tau
        else:
            self.phase = 0.0
        self.side = 0.01 * self.weight * math.sin(self.phase)
        self.vertical = -0.015 * self.weight * math.sin(2 * self.phase)
        if self.pulse > 0:
            self.pulse = max(0.0, self.pulse - dt)
            t = 1 - self.pulse / 0.26
            if t < 0.65:
                self.vertical -= self.depth * math.sin(math.pi * t / 0.65) ** 2
            else:
                self.vertical += 0.12 * self.depth * math.sin(math.pi * (t - 0.65) / 0.35) ** 2


class SprintView:
    """Borrow the perspective lens during navigation without changing camera framing."""
    def __init__(self, context, camera, prefs):
        self.amount = prefs.sprint_fov / 100 if prefs else 0.10
        self.level = 0.0
        self.owner = camera.data if camera else context.space_data
        if camera:
            data = self.owner
            animation = data.animation_data
            # Do not fight animation evaluation or attempt to edit linked data.
            if (data.type != 'PERSP' or not data.is_editable or data.is_property_readonly('lens')
                    or (animation and (animation.action or animation.nla_tracks
                                       or any(d.data_path == 'lens' for d in animation.drivers)))):
                self.amount = 0.0
        elif context.region_data.view_perspective == 'ORTHO':
            self.amount = 0.0
        if self.amount:
            # Match the free 50 mm viewport. Measure a camera's actual frame,
            # independent of its shift and how far the editor has zoomed in.
            if camera:
                corners = self.owner.view_frame(scene=context.scene)
                span = max(max(v[i] for v in corners) - min(v[i] for v in corners)
                           for i in (0, 1))
                width_at_unit_depth = span / abs(corners[0].z)
            else:
                width_at_unit_depth = 72.0 / self.owner.lens
            self.amount *= min(1.0, width_at_unit_depth / (72.0 / 50.0))
        self.original = self.applied = None

    def update(self, seconds, run, base_speed, walking):
        # Base speed includes the wheel, but excludes fast/slow modifiers.
        # Scale the transition rate too so reduced effects don't flash on.
        limit = min(1.0, base_speed / 4.0) * (1.0 if walking else 0.5)
        run *= limit
        if not self.amount or run == self.level:
            return False
        if self.original is None:
            self.original = self.owner.lens
        elif self.owner.lens != self.applied:
            # An external lens change takes ownership over our preview.
            self.amount = self.level = 0.0
            self.original = self.applied = None
            return False
        step = seconds * max(limit, self.level)
        self.level += max(-step / 0.10, min(step / 0.15, run - self.level))
        if self.level < 1e-6:
            self.restore()
        else:
            self.owner.lens = self.original / (1 + self.amount * self.level)
            self.applied = self.owner.lens
        return True

    def restore(self):
        if self.original is not None and self.owner.lens == self.applied:
            self.owner.lens = self.original
        self.original = self.applied = None
        self.level = 0.0
