"""
live delta against a reference lap, overall and per sector.

the delta bar every sim racer knows works on distance, not time: at the point
on track where you are now, how long had the reference lap taken to get here?
subtract, and you have the number. doing it on elapsed time instead compares
two different pieces of road and tells you nothing.

that needs a position along the lap, which gt7 does not send. sectors/map.py
supplies it, from the reference lines calibrated out of the capture sessions,
and the same machinery gives the sector boundaries so the delta can be split
the way the game splits it.

    tracker = DeltaTracker(track)
    tracker.update(lap_time_s, dist_m)      # every packet
    tracker.delta_to_best                   # seconds, + is slower
    tracker.sector_deltas("previous")       # per sector, so far this lap
"""

from bisect import bisect_left
from dataclasses import dataclass, field

#: resolution of a stored reference lap, in metres. 5 m is finer than the
#: ~1 m a car covers between packets at racing speed, so the interpolation
#: below is never the limiting factor.
TRACE_STEP_M = 5.0


class LapTrace:
    """a completed lap stored as time-at-distance, ready to compare against.

    samples land on a fixed distance grid so looking up "how long had this lap
    taken by 1,240 m" is an array index rather than a search."""

    def __init__(self, track, lap_time_s, sectors=None, label=""):
        self.track = track
        self.lap_time_s = lap_time_s
        self.sectors = list(sectors or [])
        self.label = label
        self.n = max(2, int(track.length_m / TRACE_STEP_M) + 1)
        self.step = track.length_m / (self.n - 1)
        self.t = [None] * self.n

    @classmethod
    def record(cls, track, samples, lap_time_s, sectors=None, label=""):
        """build from (dist_m, lap_time_s) pairs collected over a lap."""
        tr = cls(track, lap_time_s, sectors, label)
        for d, t in samples:
            k = int(round(d / tr.step))
            if 0 <= k < tr.n and (tr.t[k] is None or t < tr.t[k]):
                tr.t[k] = t
        tr._fill()
        return tr

    def _fill(self):
        """bridge gaps, so a dropped packet cannot punch a hole in the trace."""
        if self.t[0] is None:
            self.t[0] = 0.0
        if self.t[-1] is None:
            self.t[-1] = self.lap_time_s
        last = 0
        for k in range(1, self.n):
            if self.t[k] is None:
                continue
            if k - last > 1:
                a, b = self.t[last], self.t[k]
                for j in range(last + 1, k):
                    self.t[j] = a + (b - a) * (j - last) / (k - last)
            last = k

    @property
    def complete(self):
        return all(v is not None for v in self.t)

    def time_at(self, dist_m):
        """how long this lap had taken by that point, interpolated."""
        x = dist_m / self.step
        k = int(x)
        if k <= 0:
            return self.t[0]
        if k >= self.n - 1:
            return self.t[-1]
        a, b = self.t[k], self.t[k + 1]
        if a is None or b is None:
            return a if a is not None else b
        return a + (b - a) * (x - k)

    def sector_time(self, sector):
        return self.sectors[sector - 1] if len(self.sectors) >= sector else None


@dataclass
class SectorDelta:
    sector: int
    delta_s: float
    mine_s: float
    reference_s: float
    live: bool          # True while the sector is still running


class DeltaTracker:
    """keeps the references and answers the live questions.

    three references are maintained because they answer different questions:
    `previous` is "am I improving", `best` is "is this a personal best lap",
    and `ghost` is whatever lap the user loaded to chase."""

    def __init__(self, track):
        self.track = track
        self.previous = None
        self.best = None
        self.ghost = None

        self.lap_time_s = 0.0
        self.dist_m = 0.0
        self.sector = 1
        self._samples = []
        self._sector_opened = 0.0
        self._sector_times = []

    # -- references --------------------------------------------------------
    def set_ghost(self, trace):
        self.ghost = trace

    def reference(self, which):
        return {"previous": self.previous, "best": self.best,
                "ghost": self.ghost}.get(which)

    # -- live --------------------------------------------------------------
    def update(self, lap_time_s, dist_m, sector=None):
        """one packet's worth. dist_m comes from Track.locate()."""
        self.lap_time_s = lap_time_s
        self.dist_m = dist_m
        if sector is not None:
            self.sector = sector
        self._samples.append((dist_m, lap_time_s))

    def delta_to(self, which="best"):
        """seconds ahead (negative) or behind (positive) that reference, right
        here on the road. None when there is no such reference yet."""
        ref = self.reference(which)
        if ref is None or not self._samples:
            return None
        return self.lap_time_s - ref.time_at(self.dist_m)

    @property
    def delta_to_best(self):
        return self.delta_to("best")

    @property
    def delta_to_previous(self):
        return self.delta_to("previous")

    def sector_deltas(self, which="previous"):
        """per sector for the lap in progress: every sector already finished,
        plus the one being driven, which updates continuously."""
        ref = self.reference(which)
        if ref is None:
            return []
        out = []
        for k, mine in enumerate(self._sector_times, 1):
            r = ref.sector_time(k)
            if r is not None:
                out.append(SectorDelta(k, mine - r, mine, r, live=False))
        k = len(self._sector_times) + 1
        if k <= self.track.sectors:
            r = ref.sector_time(k)
            if r is not None:
                # how far into this sector the reference had got by here
                opened = self.track.boundary_m(k - 1) if k > 1 else 0.0
                ref_here = ref.time_at(self.dist_m) - ref.time_at(opened)
                mine = self.lap_time_s - self._sector_opened
                out.append(SectorDelta(k, mine - ref_here, mine, ref_here,
                                       live=True))
        return out

    def best_sector_deltas(self):
        """this lap's finished sectors against the best ever seen for each,
        which is what tells you where a theoretical best is hiding."""
        if self.best is None:
            return []
        return [SectorDelta(k, mine - r, mine, r, live=False)
                for k, mine in enumerate(self._sector_times, 1)
                if (r := self.best.sector_time(k)) is not None]

    # -- events ------------------------------------------------------------
    def sector_done(self, sector, time_s):
        self._sector_times.append(time_s)
        self._sector_opened = self.lap_time_s

    def lap_done(self, lap_time_s, sectors, keep=True):
        """close the lap and promote it to a reference if it is worth keeping.

        returns the LapTrace, or None if the lap was not clean enough to use
        (short on samples, or missing a sector)."""
        samples, self._samples = self._samples, []
        self._sector_times = []
        self._sector_opened = 0.0

        if not keep or len(samples) < 50 or len(sectors) != self.track.sectors:
            return None
        trace = LapTrace.record(self.track, samples, lap_time_s, sectors)
        self.previous = trace
        if self.best is None or lap_time_s < self.best.lap_time_s:
            trace.label = "best"
            self.best = trace
        return trace

    def abandon_lap(self):
        """driver reset, pitted or went off: drop the partial lap."""
        self._samples = []
        self._sector_times = []
        self._sector_opened = 0.0
