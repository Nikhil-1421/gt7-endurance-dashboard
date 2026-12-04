"""ahead of or behind a reference lap, at the place the car is now.

the comparison is by place, not by time: where the car is now, how long had
the reference lap taken to get there? the reference is one lap's trace, a path
with a packet count at every point. the car's position is dropped onto that
path, the count is read off between the two points either side, and the
packets this lap has taken so far are set against it.

it needs no map of the track, so it works on any layout.
"""

import math
from dataclasses import dataclass

from gt7endurance.tracking.trace import LapTrace

# every this many packets of the reference lap is a point of its path
STEP = 3
# points of the path looked at behind and ahead of where the car last was on it
BEHIND, AHEAD = 3, 16
# further than this from the reference lap's path, the car is not on it
LOST_M = 60.0
# while off the path, the whole of it is searched this often, in packets
SEARCH_EVERY = 30
# a trace missing more than this share of its packets is no reference
MISSING = 0.02


@dataclass(frozen=True)
class ReferenceLap:
    ticks: tuple[int, ...]
    x: tuple[float, ...]
    z: tuple[float, ...]
    # packets the whole lap took
    lap_ticks: int

    @classmethod
    def of(cls, trace: LapTrace, lap_ticks: int) -> "ReferenceLap":
        if len(trace) < 4 * STEP or trace.missed > MISSING * lap_ticks \
                or lap_ticks - trace.ticks[-1] > MISSING * lap_ticks + 1:
            raise ValueError("too little of the lap was seen to compare against it")
        keep = sorted({*range(0, len(trace), STEP), len(trace) - 1})
        return cls(tuple(trace.ticks[i] for i in keep), tuple(trace.x[i] for i in keep),
                   tuple(trace.z[i] for i in keep), lap_ticks)

    def nearest(self, x: float, z: float, first: int, last: int) -> tuple[float, int, float]:
        """the closest place on a stretch of the path: how far off, which piece, how far along it."""
        best = (math.inf, first, 0.0)
        for index in range(max(first, 0), min(last, len(self.ticks) - 2) + 1):
            ax, az = self.x[index], self.z[index]
            dx, dz = self.x[index + 1] - ax, self.z[index + 1] - az
            length = dx * dx + dz * dz
            along = 0.0 if not length else min(1.0, max(0.0, ((x - ax) * dx + (z - az) * dz) / length))
            off = math.hypot(x - ax - along * dx, z - az - along * dz)
            if off < best[0]:
                best = (off, index, along)
        return best

    @property
    def length(self) -> float:
        """metres along the path."""
        return sum(math.hypot(self.x[i + 1] - self.x[i], self.z[i + 1] - self.z[i])
                   for i in range(len(self.x) - 1))

    def ticks_at(self, index: int, along: float) -> float:
        return self.ticks[index] + along * (self.ticks[index + 1] - self.ticks[index])


# two laps are of the same road when they are this close in length and this share of one
# lies on the path of the other
SAME_LENGTH = 0.03
SAME_SHARE = 0.9
SAME_POINTS = 40


def same_road(lap: ReferenceLap, other: ReferenceLap) -> bool:
    """whether two laps were driven round the same layout, by where they went."""
    if abs(lap.length - other.length) > SAME_LENGTH * max(lap.length, other.length):
        return False
    step = max(1, len(lap.ticks) // SAME_POINTS)
    places = range(0, len(lap.ticks), step)
    on = sum(1 for i in places
             if other.nearest(lap.x[i], lap.z[i], 0, len(other.ticks))[0] <= LOST_M)
    return on >= SAME_SHARE * len(places)


# a lap is timed from where it began. one that began at the line, or on a grid short of it,
# can be set against a lap timed from the line; one that began further round, out of the
# pits, cannot: it would be ahead by the road it never drove. as shares of the reference lap
AT_THE_LINE = 0.005
GRID_BEFORE_THE_LINE = 0.10


def begins_like(reference: ReferenceLap, x: float, z: float) -> bool:
    """whether a lap that began here can be set against the reference lap."""
    off, index, along = reference.nearest(x, z, 0, len(reference.ticks))
    if off > LOST_M:
        return False
    share = reference.ticks_at(index, along) / reference.lap_ticks
    return share <= AT_THE_LINE or share >= 1 - GRID_BEFORE_THE_LINE


class LiveDelta:
    """follows the lap in progress along a reference lap."""

    def __init__(self, reference: ReferenceLap):
        self.reference = reference
        self._at: int | None = None
        self._off_for = 0

    def lap_started(self) -> None:
        """a lap starts where the reference lap started."""
        self._at = 0
        self._off_for = 0

    def lost(self) -> None:
        self._at = None
        self._off_for = 0

    def update(self, ticks: int, x: float, z: float) -> float | None:
        """packets behind the reference lap here, negative when ahead; None off its path.

        ticks is how many packets the lap in progress has taken to this one.
        """
        reference = self.reference
        off, index, along = math.inf, 0, 0.0
        if self._at is not None:
            off, index, along = reference.nearest(x, z, self._at - BEHIND, self._at + AHEAD)
        if off > LOST_M:
            self._at = None
            self._off_for += 1
            if self._off_for % SEARCH_EVERY != 1:
                return None
            off, index, along = reference.nearest(x, z, 0, len(reference.ticks))
            if off > LOST_M:
                return None
        self._at, self._off_for = index, 0
        behind = ticks - reference.ticks_at(index, along)
        # the start and the end of a lap are the same place: half a lap out is the wrong one
        return behind if abs(behind) < reference.lap_ticks / 2 else None
