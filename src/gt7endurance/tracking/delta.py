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


# a lap is timed from where it began, and that is not always the line: a grid puts the
# front of the field past it, a rolling start lets the cars go further round still, and a
# lap out of the pits begins where the pit lane ends. read against a lap timed from the
# line, such a lap would be ahead by the road it never drove. so it is read over the road
# it has driven: against what the reference lap took from the same place to here.
# a beginning this near the line is the line, seen a packet early or late
AT_THE_LINE_TICKS = 3


def began_at(reference: ReferenceLap, x: float, z: float) -> float | None:
    """packets into the reference lap at the place a lap began: 0 at the line, negative on
    a grid short of it, positive past it. None when that place is not on its path."""
    off, index, along = reference.nearest(x, z, 0, len(reference.ticks))
    if off > LOST_M:
        return None
    at = reference.ticks_at(index, along)
    if at > reference.lap_ticks / 2:
        at -= reference.lap_ticks
    return 0.0 if abs(at) <= AT_THE_LINE_TICKS else at


def behind_since(ticks: int, here: float, began: float, lap_ticks: int) -> float | None:
    """packets behind the reference lap over the road driven since this lap began.

    here is how far into the reference lap this place is, began how far into
    it the lap began. the line may lie between the two or not.
    """
    since = (here - began) % lap_ticks
    behind = ticks - since
    # the start and the end of a lap are the same place: half a lap out is the wrong one
    return behind if abs(behind) < lap_ticks / 2 else None


class LiveDelta:
    """follows the lap in progress along a reference lap."""

    def __init__(self, reference: ReferenceLap):
        self.reference = reference
        self._at: int | None = None
        self._off_for = 0
        # how many packets into the reference lap the car's place was at the last packet
        self.here: float | None = None

    def lap_started(self) -> None:
        """a lap starts where the reference lap started."""
        self._at = 0
        self._off_for = 0

    def lost(self) -> None:
        self._at = None
        self._off_for = 0
        self.here = None

    def place(self, x: float, z: float) -> float | None:
        """how many packets into the reference lap this place is; None off its path."""
        reference = self.reference
        off, index, along = math.inf, 0, 0.0
        if self._at is not None:
            off, index, along = reference.nearest(x, z, self._at - BEHIND, self._at + AHEAD)
            past = self._at + AHEAD - (len(reference.ticks) - 2)
            if past > 0:
                # the end of the lap runs on into its beginning: a lap begun on a grid short
                # of the line crosses it with no change of lap to say so
                over = reference.nearest(x, z, 0, past)
                if over[0] < off:
                    off, index, along = over
        if off > LOST_M:
            self._at = None
            self._off_for += 1
            if self._off_for % SEARCH_EVERY != 1:
                return None
            off, index, along = reference.nearest(x, z, 0, len(reference.ticks))
            if off > LOST_M:
                return None
        self._at, self._off_for = index, 0
        return reference.ticks_at(index, along)

    def update(self, ticks: int, x: float, z: float, began: float = 0.0) -> float | None:
        """packets behind the reference lap here, negative when ahead; None off its path.

        ticks is how many packets the lap in progress has taken to this one,
        began where it began as began_at gives it.
        """
        self.here = here = self.place(x, z)
        if here is None:
            return None
        return behind_since(ticks, here, began, self.reference.lap_ticks)
