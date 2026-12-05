"""the racing line of one lap, and what can be timed and judged against it.

telemetry has no sector times and no pit or off-track flag, but it has the
car's position. the path of one lap seen whole is kept as the racing line.
from it come sector gates, placed so that each sector took the same time on
that lap, and a measure of how far from the line the car is at any moment.

where the game's own sector boundaries are known for the layout (sectors/),
they are gates too, and the equal-time gates are placed inside each of the
game's sectors instead of round the whole lap. a game sector's time is then
the sum of its parts, and nothing else about the timing changes.
"""

import math
from dataclasses import dataclass, field

TICK_S = 1001 / 60000
# one point kept in every this many packets, a tenth of a second apart
STEP = 6
SECTOR_SECONDS = 30
MIN_SECTORS, MAX_SECTORS = 3, 12
GATE_HALF_WIDTH_M = 40.0
LOST_M = 150.0
# a lap is a whole lap when its end comes back to within this of its early part
CLOSES_WITHIN_M = 15.0


# two lines are of one road when this share of each lies along the other, going the same
# way round. places are compared in squares this size and their neighbours, so a line may
# sit up to a square or two from the other: the width of a track, not of a different one
ROAD_CELL_M = 10.0
SAME_ROAD_SHARE = 0.95
SAME_ROAD_BOX = 0.7
# a first lap is not a whole one: it begins on a grid, past the line, or where the pit lane
# ends. it still covers this much of the road
MOST_OF_A_LAP = 0.75


def _box(points) -> tuple[float, float, float, float]:
    xs, zs = [p[0] for p in points], [p[1] for p in points]
    return min(xs), min(zs), max(xs), max(zs)


def _boxes_agree(a, b) -> bool:
    left, top, right, bottom = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    if left >= right or top >= bottom:
        return False
    shared = (right - left) * (bottom - top)
    both = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - shared
    return shared >= SAME_ROAD_BOX * both


def _lies_along(points, other, share: float = SAME_ROAD_SHARE) -> bool:
    """whether this share of one line's points lie on another's, met in the order the
    other is driven."""
    cells = {}
    for index, point in enumerate(other):
        cells.setdefault((int(point[0] // ROAD_CELL_M), int(point[1] // ROAD_CELL_M)), index)
    met = []
    for point in points:
        cx, cz = int(point[0] // ROAD_CELL_M), int(point[1] // ROAD_CELL_M)
        near = [cells[key] for key in ((cx + dx, cz + dz) for dx in (-1, 0, 1) for dz in (-1, 0, 1))
                if key in cells]
        if near:
            met.append(min(near))
    if len(met) < share * len(points):
        return False
    half = len(other) / 2
    onward = sum(1 for here, there in zip(met, met[1:]) if (there - here) % len(other) < half)
    return onward >= SAME_ROAD_SHARE * (len(met) - 1)


def same_road(a, b) -> bool:
    """whether two laps' points, each (x, z, ...) in the order driven, are laps of one
    layout driven the same way. layouts that share all but a twentieth of their road, a
    chicane taken or not, are not told apart by this."""
    if len(a) < 2 or len(b) < 2 or not _boxes_agree(_box(a), _box(b)):
        return False
    return _lies_along(a, b) and _lies_along(b, a)


def most_of_a_lap_of(lap, road) -> bool:
    """whether a lap's points, which need not go all the way round, are a lap of this road."""
    if len(lap) < 2 or len(road) < 2:
        return False
    return _lies_along(lap, road) and _lies_along(road, lap, MOST_OF_A_LAP)


@dataclass(frozen=True)
class RacingLine:
    # (x, z, speed in m/s) along the lap
    points: tuple[tuple[float, float, float], ...]
    # (x, z, direction x, direction z): crossed in order, the last sector ends at the finish line
    gates: tuple[tuple[float, float, float, float], ...]
    # how many of the sectors make up each of the game's own, in order; empty when the
    # game's boundaries are not known for this layout
    groups: tuple[int, ...] = ()
    # how high the road is at each point, in the game's own terms; empty in lines kept
    # before heights were. two tracks can lie over each other on the map and not in height
    heights: tuple[float, ...] = ()

    @property
    def sectors(self) -> int:
        return len(self.gates) + 1

    def grouped(self, values) -> tuple | None:
        """one lap's sector times summed into the game's sectors; None where a part is missing."""
        if not self.groups or len(values) != self.sectors:
            return None
        out, at = [], 0
        for size in self.groups:
            part = values[at:at + size]
            out.append(None if any(v is None for v in part) else sum(part))
            at += size
        return tuple(out)

    @classmethod
    def build(cls, trace: list[tuple[float, float, float]],
              splits: tuple[float, ...] = ()) -> "RacingLine":
        """a line from one lap's packets, each (x, z, speed), in order.

        splits are where on this lap the game's sector boundaries were
        crossed, as positions in the trace, which need not be whole.
        """
        if len(trace) < 20 * STEP:
            raise ValueError("a lap is needed to build a racing line")
        # a lap that began partway round, as the first of a free run does, leaves a gap
        end_x, end_z, _ = trace[-1]
        if min(math.hypot(x - end_x, z - end_z) for x, z, _ in trace[:len(trace) // 5]) \
                > CLOSES_WITHIN_M:
            raise ValueError("the lap does not come back to where it began")
        points = tuple((round(x, 2), round(z, 2), round(v, 2)) for x, z, v in trace[::STEP])
        if splits:
            return cls(points, *cls._within(trace, splits))
        sectors = min(max(round(len(trace) * TICK_S / SECTOR_SECONDS), MIN_SECTORS), MAX_SECTORS)
        gates = []
        for k in range(1, sectors):
            at = round(len(trace) * k / sectors)
            (x0, z0, _), (x1, z1, _) = trace[at - 3], trace[at + 3]
            length = math.hypot(x1 - x0, z1 - z0) or 1.0
            gates.append((round(trace[at][0], 2), round(trace[at][1], 2),
                          round((x1 - x0) / length, 4), round((z1 - z0) / length, 4)))
        return cls(points, tuple(gates))

    @staticmethod
    def _within(trace, splits) -> tuple[tuple, tuple]:
        """gates at the game's boundaries, with each game sector divided into parts of equal time."""
        last = len(trace) - 1
        if list(splits) != sorted(splits) or not all(3 <= s <= last - 3 for s in splits):
            raise ValueError("the game's sector boundaries are not in order on this lap")

        def gate(at: float) -> tuple[float, float, float, float]:
            # the point between two packets, and the way the car was heading through it
            whole = min(int(at), last - 1)
            share = at - whole
            x = trace[whole][0] + share * (trace[whole + 1][0] - trace[whole][0])
            z = trace[whole][1] + share * (trace[whole + 1][1] - trace[whole][1])
            (x0, z0, _), (x1, z1, _) = trace[max(whole - 3, 0)], trace[min(whole + 3, last)]
            length = math.hypot(x1 - x0, z1 - z0) or 1.0
            return (round(x, 2), round(z, 2), round((x1 - x0) / length, 4),
                    round((z1 - z0) / length, 4))

        gates, groups = [], []
        edges = [0.0, *splits, float(len(trace))]
        for start, end in zip(edges, edges[1:]):
            parts = max(1, round((end - start) * TICK_S / SECTOR_SECONDS))
            groups.append(parts)
            gates.extend(gate(start + (end - start) * k / parts) for k in range(1, parts))
            if end < len(trace):
                gates.append(gate(end))
        return tuple(gates), tuple(groups)

    def locate(self, x: float, z: float, hint: int | None = None) -> tuple[float, int]:
        """distance from the line in metres, and the index of the nearest stretch of it."""
        count = len(self.points)
        best, where = math.inf, 0
        if hint is not None:
            for step in range(-6, 61):
                index = (hint + step) % count
                distance = self._to_segment(x, z, index)
                if distance < best:
                    best, where = distance, index
        if best > LOST_M:
            for index in range(count):
                distance = self._to_segment(x, z, index)
                if distance < best:
                    best, where = distance, index
        return best, where

    def _to_segment(self, x: float, z: float, index: int) -> float:
        ax, az, _ = self.points[index]
        bx, bz, _ = self.points[(index + 1) % len(self.points)]
        dx, dz = bx - ax, bz - az
        length = dx * dx + dz * dz
        along = 0.0 if not length else min(1.0, max(0.0, ((x - ax) * dx + (z - az) * dz) / length))
        return math.hypot(x - ax - along * dx, z - az - along * dz)

    def speed_at(self, index: int) -> float:
        return self.points[index][2]

    def packets_between(self, start: int, end: int) -> int:
        """packets the line's own lap took from one index round to another."""
        return ((end - start) % len(self.points)) * STEP

    def as_dict(self) -> dict:
        out = {"points": [list(p) for p in self.points], "gates": [list(g) for g in self.gates]}
        if self.groups:
            out["groups"] = list(self.groups)
        if self.heights:
            out["heights"] = list(self.heights)
        return out

    @classmethod
    def from_dict(cls, data: dict) -> "RacingLine":
        return cls(tuple(tuple(p) for p in data["points"]), tuple(tuple(g) for g in data["gates"]),
                   tuple(data.get("groups", ())), tuple(data.get("heights", ())))


@dataclass(frozen=True)
class SectorLap:
    # milliseconds of real time per sector; None where a sector could not be timed
    ms: tuple[int | None, ...]
    # what happened in each sector: "pit", "off"
    flags: tuple[tuple[str, ...], ...]

    def as_dict(self) -> dict:
        return {"ms": list(self.ms), "flags": [list(f) for f in self.flags]}


@dataclass
class SectorTimer:
    """times the sectors of the lap in progress from gate crossings."""

    line: RacingLine
    _start: int | None = None
    _gate: int = 0
    _before: tuple[int, float] | None = None
    _crossings: list[float] = field(default_factory=list)
    _flags: list[set] = field(default_factory=list)

    def lap_started(self, packet_id: int | None) -> None:
        """the lap counter went up on this packet; None when the start of the lap was not seen."""
        self._start = packet_id
        self._gate = 0
        self._before = None
        self._crossings = []
        self._flags = [set() for _ in range(self.line.sectors)]

    def feed(self, packet_id: int, x: float, z: float, flags=()) -> None:
        if not self._flags:
            return
        self._flags[min(self._gate, self.line.sectors - 1)].update(flags)
        if self._gate >= len(self.line.gates):
            return
        gx, gz, dx, dz = self.line.gates[self._gate]
        ahead = (x - gx) * dx + (z - gz) * dz
        aside = abs((z - gz) * dx - (x - gx) * dz)
        before, self._before = self._before, (packet_id, ahead)
        if before is None or not before[1] < 0 <= ahead or aside > GATE_HALF_WIDTH_M:
            return
        # the gate lies between the last packet and this one
        share = -before[1] / (ahead - before[1])
        self._crossings.append(before[0] + share * (packet_id - before[0]))
        self._gate += 1
        self._before = None

    def so_far(self) -> tuple[int, ...]:
        """times of the sectors finished on the lap in progress; none if its start was not seen."""
        if self._start is None:
            return ()
        marks = [self._start, *self._crossings]
        return tuple(round((b - a) * 1001 / 60) for a, b in zip(marks, marks[1:]))

    def relabel(self, old: str, new: str) -> None:
        """change a flag on the lap in progress."""
        for flags in self._flags:
            if old in flags:
                flags.discard(old)
                flags.add(new)

    def lap_completed(self, packet_id: int) -> SectorLap | None:
        """sector times of the lap that ended on this packet. the next lap starts on it."""
        result = None
        if self._flags:
            # the way into the pits leaves the line before it is known to be the pits
            flags = tuple(tuple(sorted(f - {"off"} if "pit" in f else f)) for f in self._flags)
            whole = self._start is not None and len(self._crossings) == len(self.line.gates)
            if whole:
                marks = [self._start, *self._crossings, packet_id]
                ms = tuple(round((b - a) * 1001 / 60) for a, b in zip(marks, marks[1:]))
            else:
                ms = (None,) * self.line.sectors
            result = SectorLap(ms, flags)
        self.lap_started(packet_id)
        return result
