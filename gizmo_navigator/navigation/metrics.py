# SPDX-License-Identifier: GPL-3.0-or-later
"""File-session diagnostics. Keep only bounded aggregates and plain values."""
from time import perf_counter


class Timing:
    __slots__ = ("count", "total", "peak")

    def __init__(self):
        self.count = self.total = self.peak = 0

    def add(self, ms):
        self.count += 1
        self.total += ms
        self.peak = max(self.peak, ms)


class Statistics:
    def __init__(self):
        self.enabled = False
        self.reset()

    def reset(self):
        self.rows = {}
        self.rebuilds = 0
        self.last_rebuild = None
        self.compared = self.mismatches = self.errors = 0
        self.differences = {}
        self.last_difference = ""
        self.next_check = 0

    def record(self, action, reason, start):
        ms = (perf_counter() - start) * 1000
        key = action, reason
        row = self.rows.get(key)
        if row is None:
            row = self.rows[key] = Timing()
        row.add(ms)
        if action == "Rebuilt":
            self.rebuilds += 1
            self.last_rebuild = reason, ms
        return ms

    def by_cost(self):
        return sorted(self.rows.items(), key=lambda item: -item[1].total)

    def compare(self, origin, direction, distance, indexed, reference):
        self.compared += 1
        if indexed[0] != reference[0]:
            issue = "Extra hit" if indexed[0] else "Missing hit"
        elif not indexed[0]:
            return
        # Compare world points, allowing for single-precision coordinates.
        # Walk treats opposite windings as the same supporting plane.
        elif (indexed[1] - reference[1]).length > max(0.0001, 2e-6 * reference[1].length):
            issue = "Position"
        elif abs(indexed[2].dot(reference[2])) < 0.999:
            issue = "Normal"
        else:
            return
        self.mismatches += 1
        self.differences[issue] = self.differences.get(issue, 0) + 1
        name = reference[4].name if reference[0] and reference[4] else "-"
        self.last_difference = (
            f"{issue} | reference object {name} | origin {tuple(origin)} | direction {tuple(direction)} | distance {distance}"
            f" | index {indexed[:3]} | reference {reference[:3]}")

    def report(self):
        lines = ["Walk collision statistics (file session)",
                 "Action\tReason\tCount\tTotal ms\tAverage ms\tPeak ms"]
        for (action, reason), row in self.by_cost():
            lines.append(f"{action}\t{reason}\t{row.count}\t{row.total:.4f}\t"
                         f"{row.total / row.count:.4f}\t{row.peak:.4f}")
        lines.append(f"Compared {self.compared} | Differences {self.mismatches} | Errors {self.errors}")
        for issue, count in self.differences.items():
            lines.append(f"{issue}\t{count}")
        if self.last_difference:
            lines.append(self.last_difference)
        return "\n".join(lines)


stats = Statistics()
