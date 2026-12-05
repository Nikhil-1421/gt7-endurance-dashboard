"""one lap set against another by place.

lap a is the lap the other is set against. every packet of lap b is put on lap
a's road: how many metres along it the car was. by place and not by distance
driven, so laps on different lines, and laps that began somewhere else, are
compared where they actually were. from that either lap can be read at any
metre of lap a's road, and the time between them counted over any stretch.
"""

import math
from bisect import bisect_left, bisect_right
from itertools import chain

from gt7endurance.tracking.corners import Corner, distances
from gt7endurance.tracking.trace import LapTrace

# further than this from lap a's road, a packet is not on it
LOST_M = 60.0
# packets of lap a looked at behind and ahead of where lap b last was on it
BEHIND, AHEAD = 5, 60
# while off the road, the whole of it is searched this often, in packets
SEARCH_EVERY = 30
# two packets of a lap further apart than this on the road have a hole between them
HOLE_M = 30.0
# the two laps cover the same road to within this of each end of it
END_M = 30.0
# a corner closer than this to where the laps begin has no run up to it worth a piece
RUN_UP_M = 30.0


def place(a: LapTrace, b: LapTrace, metres: list[float] | None = None) -> list[float | None]:
    """for each packet of lap b, how far along lap a's road it is; None where it is not on it."""
    metres = metres or distances(a)
    ax, az, n, total = a.x, a.z, len(a), metres[-1]
    out: list[float | None] = [None] * len(b)
    at = -1
    for i in range(len(b)):
        if at < 0 and i % SEARCH_EVERY:
            continue
        x, z = b.x[i], b.z[i]
        if at < 0:
            looked = range(n)
        else:
            # a lap that begins at the line is, for a packet or two, nearest the end of lap
            # a's road: from there the way on is round to the start of it
            looked = chain(range(max(0, at - BEHIND), min(n - 1, at + AHEAD) + 1),
                           range(0, at + AHEAD - (n - 1) + 1))
        best, j = math.inf, -1
        for k in looked:
            off = (ax[k] - x) ** 2 + (az[k] - z) ** 2
            if off < best:
                best, j = off, k
        if best > LOST_M ** 2:
            at = -1
            continue
        at = j

        def part_of(p, q):
            dx, dz = ax[q] - ax[p], az[q] - az[p]
            length = dx * dx + dz * dz
            return ((x - ax[p]) * dx + (z - az[p]) * dz) / length if length else 0.0

        # between this packet of lap a and the one after it, or the one before
        k = min(n - 1, j + 1)
        part = part_of(j, k)
        if part < 0 and j > 0:
            j, k = j - 1, j
            part = part_of(j, k)
        out[i] = metres[j] + min(1.0, max(0.0, part)) * (metres[k] - metres[j])
    # a lap begun short of the line is on the end of lap a's road before it is on the start;
    # one that runs a packet past where lap a ended is, there, off the end of it
    before = None
    for i, value in enumerate(out):
        if value is None:
            continue
        if before is not None and before - value > total / 2:
            if i >= len(out) / 2:
                out[i:] = [None] * (len(out) - i)
                break
            out[:i] = [None] * i
        before = value
    return out


class Along:
    """a lap read by the metre of lap a's road."""

    def __init__(self, trace: LapTrace, metres: list[float | None], tick_s: float = 1 / 60):
        self.trace, self.metres, self.tick_s = trace, metres, tick_s
        # the packets that took the lap on along the road, and where each was
        self.at: list[float] = []
        self.packet: list[int] = []
        for i, metre in enumerate(metres):
            if metre is not None and (not self.at or metre > self.at[-1]):
                self.at.append(metre)
                self.packet.append(i)

    @classmethod
    def own(cls, trace: LapTrace, tick_s: float = 1 / 60) -> "Along":
        """lap a itself."""
        return cls(trace, distances(trace), tick_s)

    @property
    def first(self) -> float | None:
        return self.at[0] if self.at else None

    @property
    def last(self) -> float | None:
        return self.at[-1] if self.at else None

    def _between(self, metre: float) -> tuple[int, int, float] | None:
        """the two packets either side of a metre, and how far from the first to the second."""
        if not self.at or not self.at[0] - 0.5 <= metre <= self.at[-1] + 0.5:
            return None
        hi = min(max(bisect_left(self.at, metre), 1), len(self.at) - 1) if len(self.at) > 1 else 0
        lo = max(hi - 1, 0)
        span = self.at[hi] - self.at[lo]
        if span > HOLE_M:
            return None
        part = min(1.0, max(0.0, (metre - self.at[lo]) / span)) if span else 0.0
        return self.packet[lo], self.packet[hi], part

    def read(self, column, metre: float) -> float | None:
        """a column of the trace at a metre, between the packets either side of it."""
        found = self._between(metre)
        if found is None:
            return None
        lo, hi, part = found
        return column[lo] + part * (column[hi] - column[lo])

    def seconds(self, metre: float) -> float | None:
        """how long into the lap the car was there."""
        ticks = self.read(self.trace.ticks, metre)
        return None if ticks is None else ticks * self.tick_s

    def packet_at(self, metre: float) -> int | None:
        """the packet nearest a metre."""
        found = self._between(metre)
        if found is None:
            return None
        lo, hi, part = found
        return hi if part >= 0.5 else lo

    def packets(self, from_m: float, to_m: float) -> range:
        """every packet of the lap from one metre to another, the ones that stood still too."""
        lo = bisect_left(self.at, from_m)
        hi = bisect_right(self.at, to_m) - 1
        if lo >= len(self.at) or hi < lo:
            return range(0)
        return range(self.packet[lo], self.packet[hi] + 1)

    def where(self, packet: int) -> float | None:
        return self.metres[packet]


def shared_road(a: Along, b: Along) -> tuple[float, float]:
    """the stretch of lap a's road that both laps' packets cover: lap b is a metre or two
    short of each end, and much shorter if it began part-way round."""
    start = b.first if b.first is not None and b.first < END_M else 0.0
    end = b.last if b.last is not None and a.last - b.last < END_M else a.last
    return max(0.0, start), min(a.last, end)


def pieces(a: Along, b: Along, cut: list[Corner]) -> list[dict]:
    """lap a's road as its corners cut it: the run to the first corner, then each corner
    with the straight after it; and the seconds each lap took over each.

    number 0 is the run to the first corner. lost_s is what lap b lost to lap a
    in the piece, None where lap b was not on the road at one end of it.
    """
    if not cut:
        return []
    start, end = shared_road(a, b)
    out = []
    first = a.where(cut[0].begins)
    if first - start > RUN_UP_M:
        out.append({"number": 0, "from_m": start, "to_m": first})
    for n, corner in enumerate(cut):
        out.append({"number": corner.number, "from_m": max(start, a.where(corner.begins)),
                    "to_m": end if n == len(cut) - 1 else a.where(corner.ends)})
    for piece in out:
        took = []
        for lap in (a, b):
            began, ended = lap.seconds(piece["from_m"]), lap.seconds(piece["to_m"])
            took.append(None if began is None or ended is None else ended - began)
        piece["a_s"], piece["b_s"] = took
        piece["lost_s"] = None if None in took else took[1] - took[0]
    # the three in which lap b lost most, where it lost anything to speak of
    worst = sorted((piece for piece in out if piece["lost_s"] is not None and piece["lost_s"] > 0.02),
                   key=lambda piece: -piece["lost_s"])
    for rank, piece in enumerate(worst[:3], start=1):
        piece["rank"] = rank
    return out
