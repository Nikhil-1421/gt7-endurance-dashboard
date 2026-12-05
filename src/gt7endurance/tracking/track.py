"""recognise the track from where the car drives.

telemetry has no track id. each time the lap counter increases at a finish
line, the detector looks for known layouts whose finish line the car just
crossed in the right direction, and compares the area the car has covered
with each layout's bounding box. a layout is accepted only when it fits well
and clearly better than any other candidate.
"""

from collections import deque
from dataclasses import dataclass

from gt7endurance import catalog
from gt7endurance.telemetry.pipeline import TelemetrySample

MIN_OVERLAP = 0.90
MIN_MARGIN = 0.10
RECENT_POSITIONS = 6


@dataclass(frozen=True)
class TrackMatch:
    track_id: int
    overlap: float
    runner_up_overlap: float | None


def overlap(a, b) -> float:
    """intersection over union of two (min_x, min_z, max_x, max_z) boxes."""
    left, top = max(a[0], b[0]), max(a[1], b[1])
    right, bottom = min(a[2], b[2]), min(a[3], b[3])
    if left >= right or top >= bottom:
        return 0.0
    shared = (right - left) * (bottom - top)
    area_a = (a[2] - a[0]) * (a[3] - a[1])
    area_b = (b[2] - b[0]) * (b[3] - b[1])
    return shared / (area_a + area_b - shared)


def _side(a, b, c) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def crosses(p0, p1, q0, q1) -> bool:
    """true when segment p0-p1 intersects segment q0-q1."""
    return (_side(p0, p1, q0) * _side(p0, p1, q1) <= 0
            and _side(q0, q1, p0) * _side(q0, q1, p1) <= 0)


def direction(p0, p1) -> str:
    # the source data labels a crossing by the sign of its x movement
    return "PX" if p1[0] > p0[0] else "NX"


# how far outside a layout's outline the car may have been and still be on that layout
OUTSIDE_M = 2.0


def inside(box, outline) -> bool:
    """true when everywhere the car went lies within a layout's outline, give or take."""
    return (box[0] >= outline[0] - OUTSIDE_M and box[1] >= outline[1] - OUTSIDE_M
            and box[2] <= outline[2] + OUTSIDE_M and box[3] <= outline[3] + OUTSIDE_M)


class TrackDetector:
    def __init__(self, bounds=None):
        self.bounds = catalog.track_bounds() if bounds is None else bounds
        # the layouts there is an outline for: no other can be found here, or ruled out
        self.known = frozenset(b.track_id for b in self.bounds)
        self.match: TrackMatch | None = None
        # layouts that fit equally well when no single one could be picked
        self.candidates: tuple[int, ...] = ()
        # how many laps have been looked at, and the layouts the last of them could be
        self.checks = 0
        self.plausible: tuple[int, ...] = ()
        self._lap_count: int | None = None
        self._recent: deque = deque(maxlen=RECENT_POSITIONS)
        self._box: list[float] | None = None

    def process(self, sample: TelemetrySample) -> TrackMatch | None:
        """feed every sample; returns the match once, at the moment it is made."""
        packet = sample.packet
        if self.match is not None or packet.lap_count < 0:
            return None

        point = (packet.position[0], packet.position[2])
        if sample.stream_restarted or sample.missed_before >= RECENT_POSITIONS:
            self._recent.clear()
        self._recent.append(point)
        self._grow(point)

        previous, self._lap_count = self._lap_count, packet.lap_count
        if previous is None or packet.lap_count < previous:
            self._box = [point[0], point[1], point[0], point[1]]
            return None
        if previous < 1 or packet.lap_count != previous + 1 or len(self._recent) < 2:
            return None

        self.match = self._identify(self._recent[0], self._recent[-1])
        return self.match

    def _grow(self, point) -> None:
        if self._box is None:
            self._box = [point[0], point[1], point[0], point[1]]
            return
        self._box[0] = min(self._box[0], point[0])
        self._box[1] = min(self._box[1], point[1])
        self._box[2] = max(self._box[2], point[0])
        self._box[3] = max(self._box[3], point[1])

    def _identify(self, start, end) -> TrackMatch | None:
        heading = direction(start, end)
        scored = sorted(
            ((overlap(self._box, b.box), b.track_id) for b in self.bounds
             if b.direction == heading and crosses(start, end, *b.line)),
            reverse=True,
        )
        self.checks += 1
        self.plausible = tuple(track_id for score, track_id in scored if score >= MIN_OVERLAP)
        if not scored or scored[0][0] < MIN_OVERLAP:
            return None
        runner_up = scored[1][0] if len(scored) > 1 else None
        if runner_up is None or scored[0][0] - runner_up >= MIN_MARGIN:
            return TrackMatch(scored[0][1], scored[0][0], runner_up)

        # layouts of one circuit can share a finish line and all but a few metres of outline.
        # the one the car stayed inside is the one being driven, if only one qualifies
        close = [(score, track_id) for score, track_id in scored
                 if score >= MIN_OVERLAP and scored[0][0] - score < MIN_MARGIN]
        outlines = {b.track_id: b.box for b in self.bounds}
        fitting = [(score, track_id) for score, track_id in close
                   if inside(self._box, outlines[track_id])]
        if len(fitting) == 1:
            return TrackMatch(fitting[0][1], fitting[0][0], runner_up)
        self.candidates = tuple(track_id for _, track_id in close)
        return None
