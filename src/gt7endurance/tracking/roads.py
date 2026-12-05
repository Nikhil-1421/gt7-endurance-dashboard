"""which known road the car is on, while its first lap there is still being driven.

a track is named for certain at the end of a lap. until then a race with no
laps before it has no track, and so no lap to beat. the places the car has
been are set beside every road whose shape and height are known, the layouts
with a sector map and the roads driven before under a name, and when only one
of them has been under the car for long enough, that is where it is. the end
of the lap bears the name out or takes it back.

what the recordings say about how careful this has to be: on the map alone,
the start of a lap at sardegna lay along laguna seca's line for fourteen
seconds and along interlagos's for thirteen. their heights were 21 m and 4 m
out, where a car on its own road is within a metre on average. layouts of one
venue share whole kilometres of road at one height, and stay undecided until
they part.
"""

from collections import deque
from dataclasses import dataclass, field

from gt7endurance.tracking.line import ROAD_CELL_M

# a place is looked at once in this many packets, a fifth of a second
SAMPLE_PACKETS = 12
# of the last this many places, this many off a road or met against its direction rule it out
RECENT, LOST = 20, 10
# a road is believed after this many places, twenty seconds, nearly all of them on it
ENOUGH, SHARE = 100, 0.9
# and at its height: this far from it at most, on average over the places on it
HEIGHT_M = 2.5


@dataclass(frozen=True)
class KnownRoad:
    track_id: int
    # the session whose lap this road is from; None for a layout's sector map
    session_id: int | None
    cells: dict
    heights: tuple
    count: int

    @classmethod
    def of(cls, track_id: int, session_id: int | None, points, heights) -> "KnownRoad":
        """a road from one lap's (x, z) places in the order driven, and the height at each."""
        cells = {}
        for index, (x, z) in enumerate(points):
            cells.setdefault((int(x // ROAD_CELL_M), int(z // ROAD_CELL_M)), index)
        return cls(track_id, session_id, cells, tuple(heights), len(points))

    def at(self, x: float, z: float) -> int | None:
        """how far along this road a place is, as an index; None when it is not on it."""
        cx, cz = int(x // ROAD_CELL_M), int(z // ROAD_CELL_M)
        near = [self.cells[key] for key in ((cx + dx, cz + dz) for dx in (-1, 0, 1)
                                            for dz in (-1, 0, 1)) if key in self.cells]
        return min(near) if near else None


@dataclass
class _Followed:
    road: KnownRoad
    on: int = 0
    out_of_height: float = 0.0
    last: int | None = None
    off: deque = field(default_factory=lambda: deque(maxlen=RECENT))
    back: deque = field(default_factory=lambda: deque(maxlen=RECENT))

    def take(self, x: float, y: float, z: float) -> bool:
        """false once the car is no longer on this road, or is going round it the other way."""
        index = self.road.at(x, z)
        self.off.append(index is None)
        if index is not None:
            self.on += 1
            self.out_of_height += abs(y - self.road.heights[index])
            if self.last is not None and index != self.last:
                self.back.append((index - self.last) % self.road.count >= self.road.count / 2)
            self.last = index
        return sum(self.off) < LOST and sum(self.back) < LOST

    def sure(self, places: int) -> bool:
        return self.on >= SHARE * places and self.out_of_height <= HEIGHT_M * self.on


class RoadFinder:
    def __init__(self, roads):
        self._followed = [_Followed(road) for road in roads]
        # every track there is a road for: one of these would be under the car if it were on it
        self.tracks = frozenset(road.track_id for road in roads)
        self._packets = 0
        self._places = 0

    @property
    def open(self) -> bool:
        """whether any road is still under the car."""
        return bool(self._followed)

    def feed(self, x: float, y: float, z: float, packets: int = 1) -> KnownRoad | None:
        """take the car's place from each packet; the road it is on, once only one is left."""
        self._packets += packets
        if self._packets < SAMPLE_PACKETS:
            return None
        self._packets = 0
        self._places += 1
        self._followed = [followed for followed in self._followed if followed.take(x, y, z)]
        if self._places < ENOUGH:
            return None
        # a road still under the car at another height is not the car's, and is no rival
        sure = [f for f in self._followed if f.sure(self._places)]
        if len({f.road.track_id for f in sure}) != 1:
            return None
        # of two laps of one track, the one from a session: it has laps to race against
        return next((f.road for f in sure if f.road.session_id is not None), sure[0].road)
