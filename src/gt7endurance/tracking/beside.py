"""the lap to beat, beside the lap being driven.

while a lap is driven the car's place on the reference lap's road is known
packet by packet (tracking/delta.py). this reads the reference lap there: what
it was doing at that place, how far to one side of its line the car is, where
its brakes go on for the corner coming, and where this lap's brakes went on for
the corner just braked for.

like the findings looked back at (tracking/findings.py), it is figures and
nothing else: the reference lap's, the car's own, and the difference.
"""

import math
from bisect import bisect_left

from gt7endurance.tracking.against import Along
from gt7endurance.tracking.corners import corners, distances
from gt7endurance.tracking.findings import BEFORE_M, PRESSED, _Lap
from gt7endurance.tracking.trace import LapTrace

# of 255, to a pedal's percent
PEDAL = 100 / 255
# a car this much further back along the reference lap than it was is on another lap
BACK_M = 100.0


class Beside:
    def __init__(self, trace: LapTrace):
        self.trace = trace
        self.metres = distances(trace)
        self.length = self.metres[-1]
        lap = Along(trace, self.metres)
        cut = corners(trace)
        # for each corner of the reference lap: where it is looked at from, where the brakes
        # go on (None when it does not brake there), and its slowest point
        self.corners = []
        for n, corner in enumerate(cut):
            at = tuple(self.metres[p] for p in (corner.begins, corner.slowest, corner.exit, corner.ends))
            floor = max(at[0] - BEFORE_M, self.metres[cut[n - 1].exit] if n else 0.0)
            on, _ = _Lap(lap, floor, at).braking()
            self.corners.append({
                "number": corner.number, "from_m": floor,
                "brakes_m": None if on is None else self.metres[on],
                "slowest_m": at[1], "slowest_kmh": trace.speed[corner.slowest] * 3.6,
                "gear": trace.gear[corner.slowest]})
        self._at: float | None = None
        self._now: dict | None = None
        # where this lap's brakes went on, by corner number, and the last such corner
        self._braked: dict[int, float] = {}
        self._last: int | None = None

    def _coming(self, metre: float) -> tuple[dict, float] | None:
        """the corner whose slowest point is next ahead, and how far ahead that is: the
        first corner of the next lap once the last one is behind."""
        if not self.corners:
            return None
        for corner in self.corners:
            if corner["slowest_m"] > metre:
                return corner, 0.0
        return self.corners[0], self.length

    def update(self, here: float | None, packet) -> None:
        """one packet of the lap being driven; here is how many packets into the reference
        lap the car's place is, None when it is not on its road."""
        if here is None:
            # where it last was is kept: coming back on further back than that is a new lap
            self._now = None
            return
        trace, ticks = self.trace, self.trace.ticks
        hi = min(max(bisect_left(ticks, here), 1), len(ticks) - 1)
        lo = hi - 1
        span = ticks[hi] - ticks[lo]
        part = min(1.0, max(0.0, (here - ticks[lo]) / span)) if span else 0.0
        metre = self.metres[lo] + part * (self.metres[hi] - self.metres[lo])
        if self._at is not None and self._at - metre > BACK_M:
            # further back along the reference lap than it was: round to the start again, or
            # a lap begun again. either way what was braked for before is not this lap's
            self._braked, self._last = {}, None
        self._at = metre

        coming = self._coming(metre)
        if coming is not None and packet.brake >= PRESSED:
            corner, lap_on = coming
            # the first packet on the brakes on the way into a corner is where this lap
            # braked for it; a corner of the next lap is that lap's to note
            if not lap_on and corner["number"] not in self._braked and metre >= corner["from_m"]:
                self._braked[corner["number"]] = metre
                self._last = corner["number"]

        near = hi if part >= 0.5 else lo
        back, on = max(near - 2, 0), min(near + 2, len(ticks) - 1)
        hx, hz = trace.x[on] - trace.x[back], trace.z[on] - trace.z[back]
        heading = math.hypot(hx, hz)
        rx = trace.x[lo] + part * (trace.x[hi] - trace.x[lo])
        rz = trace.z[lo] + part * (trace.z[hi] - trace.z[lo])
        x, _, z = packet.position
        # to the right of the reference's line is positive: on the map as the game gives it,
        # x to the right and z downward, a turn to the right is clockwise
        across = (hx * (z - rz) - hz * (x - rx)) / heading if heading else None

        def between(column) -> float:
            return column[lo] + part * (column[hi] - column[lo])

        steering = packet.steering_rad
        self._now = {
            "at_m": round(metre, 1), "length_m": round(self.length, 1),
            "line_m": None if across is None else round(across, 2),
            "reference": {"kmh": round(between(trace.speed) * 3.6, 1),
                          "throttle": round(between(trace.throttle) * PEDAL),
                          "brake": round(between(trace.brake) * PEDAL),
                          "gear": trace.gear[near],
                          "steering_deg": None if trace.steering is None
                          else round(math.degrees(between(trace.steering)), 1)},
            "own": {"kmh": round(packet.speed_mps * 3.6, 1), "throttle": round(packet.throttle * PEDAL),
                    "brake": round(packet.brake * PEDAL), "gear": packet.current_gear,
                    "steering_deg": None if steering is None else round(math.degrees(steering), 1)},
            "corner": None, "braked": None}
        if coming is not None:
            corner, lap_on = coming
            brakes = corner["brakes_m"]
            self._now["corner"] = {
                "number": corner["number"],
                # how far ahead the reference's brakes go on; negative once that place is behind
                "brake_in_m": None if brakes is None else round(brakes + lap_on - metre, 1),
                "slowest_in_m": round(corner["slowest_m"] + lap_on - metre, 1),
                "slowest_kmh": round(corner["slowest_kmh"]), "gear": corner["gear"]}
        if self._last is not None:
            mine = self._braked[self._last]
            theirs = next(c["brakes_m"] for c in self.corners if c["number"] == self._last)
            self._now["braked"] = {
                "number": self._last, "own_m": round(mine, 1),
                "reference_m": None if theirs is None else round(theirs, 1),
                # later than the reference is positive
                "apart_m": None if theirs is None else round(mine - theirs, 1)}

    def now(self) -> dict | None:
        """the reference lap at the car's place as of the last packet; None off its road."""
        return self._now
