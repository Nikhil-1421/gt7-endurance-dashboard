"""
track positioning and live sector timing for the dashboard.

gt7 never sends the driver's track position or sector times over udp -- only a
raw x/y/z. this module turns that into "sector 2, 1,240 m into the lap, 310 m
to the next split", using the reference lines and sector boundaries that
tools/sector_build.py derived from the tools/sector_capture.py calibration sessions.

    from gt7endurance.sectors import SectorMap, SectorTimer

    smap  = SectorMap.load()
    track = smap.get("Trial Mountain Circuit")
    timer = SectorTimer(track)

    for f in telemetry:                       # 60 Hz packets
        pos = track.locate(f.x, f.y, f.z)     # where on track
        for ev in timer.update(f.lap_time_s, f.x, f.y, f.z):
            print(ev)                         # splits and completed laps

if the dashboard does not know which track is loaded, feed a few seconds of
positions to SectorMap.identify() -- gt7 puts no course id in the packet, but
the path itself is unambiguous.

no dependencies. python 3.10+.
"""

import json
import math
import re
from bisect import bisect_right
from dataclasses import dataclass, field
from pathlib import Path

MAP_FILE = Path(__file__).with_name("sector_map.json")

# side of the lookup grid, in metres. a lap is indexed into these cells once at
# load so a position lookup touches a handful of points instead of thousands.
CELL_M = 25.0

# how far from the reference line a position may sit and still be believed.
# wide enough for any line through a corner, narrow enough to reject a car on
# a different part of the circuit.
MAX_OFFSET_M = 60.0

# when the previous position is known, only this much of the lap is searched.
LOCAL_WINDOW_M = 150.0

# a run of positions is only taken to be a track if on average it sits this
# close to that track's line. gt7's coordinates are local to each track, so
# unrelated circuits overlap, and a few seconds of driving somewhere else can
# stay inside MAX_OFFSET_M of a line it has nothing to do with: half the
# five-second stretches of a lap of the red bull ring, which is not calibrated,
# were named as one calibrated layout or another, 19 to 55 m off its line. laps
# on their own track sat within 6.3 m.
MATCH_OFFSET_M = 12.0

# two layouts fitting this closely are not distinguishable from the path alone.
TIE_M = 2.0


def slugify(s):
    s = s.lower().replace("ü", "u").replace("ó", "o").replace("+", " ")
    return "_".join(re.sub(r"[^a-z0-9]+", " ", s).split())


@dataclass(frozen=True)
class Position:
    """where a car is, relative to the track rather than the world."""
    dist_m: float       # distance travelled along the lap
    frac: float         # the same, as 0..1 of a lap
    sector: int         # 1-based
    sector_frac: float  # progress through that sector, 0..1
    offset_m: float     # how far off the reference line, laterally
    to_split_m: float   # distance to the next sector boundary
    index: int          # reference-line index, pass back as `hint`


@dataclass(frozen=True)
class Match:
    """the dashboard's guess at which track is loaded."""
    track: object
    offset_m: float      # mean distance from that track's reference line
    forward: float       # share of samples travelling the right way round
    runner_up: str       # next best track, if any
    margin_m: float      # how much better the winner fits than the runner-up
    tied: tuple = ()     # every layout that fits about as well

    @property
    def certain(self):
        """False when more than one calibrated layout explains the path. that
        happens for layouts sharing tarmac -- watkins glen short inside long,
        grand valley south inside highway 1. lap length settles it once the
        driver crosses the line; until then the dashboard should ask."""
        return len(self.tied) <= 1

    def __str__(self):
        if self.margin_m is None:
            return f"{self.track.name} (off {self.offset_m:.1f} m, only match)"
        if self.margin_m < 0:
            # the shorter nested layout was preferred even though a longer one
            # fits marginally better; say so rather than printing a negative
            # margin and calling it confidence
            return (f"{self.track.name} (off {self.offset_m:.1f} m; "
                    f"{self.runner_up} fits {-self.margin_m:.1f} m closer but "
                    f"is the longer layout)")
        return (f"{self.track.name} (off {self.offset_m:.1f} m, "
                f"{self.margin_m:.1f} m clear of {self.runner_up})")


@dataclass
class Split:
    """a sector completed."""
    lap: int
    sector: int
    time_s: float
    at_lap_time_s: float
    best: bool

    def __str__(self):
        return (f"lap {self.lap} S{self.sector} {self.time_s:.3f}s"
                + ("  (best)" if self.best else ""))


@dataclass
class LapDone:
    """a lap completed, with every sector accounted for."""
    lap: int
    time_s: float
    sectors: list
    complete: bool      # False if the car missed a boundary (pit, reset, off)

    def __str__(self):
        s = " ".join(f"{t:.3f}" for t in self.sectors)
        return (f"lap {self.lap} {self.time_s:.3f}s  [{s}]"
                + ("" if self.complete else "  (incomplete)"))


class Track:
    """one track's reference line and sector boundaries."""

    def __init__(self, slug, data):
        self.slug = slug
        self.name = data["name"]
        self.sectors = data["sectors"]
        self.length_m = data["length_m"]
        self.official_length_m = data.get("official_length_m")
        self.reference_lap_s = data.get("reference_lap_s")
        self.reference_sector_times = data.get("reference_sector_times") or []
        self.spacing_m = data["line_spacing_m"]
        self.line = data["line"]
        self.boundaries = data["boundaries"]
        # distance along the lap at which each sector ENDS; the last one is the
        # start/finish line itself.
        self.splits_m = [b["at_m"] for b in self.boundaries] + [self.length_m]

        self._grid = {}
        for i, (x, _y, z) in enumerate(self.line):
            self._grid.setdefault((int(x // CELL_M), int(z // CELL_M)), []).append(i)

    def __repr__(self):
        return f"<Track {self.name!r} {self.sectors} sectors {self.length_m:.0f} m>"

    # -- geometry ----------------------------------------------------------
    def _nearest(self, x, y, z, hint):
        """index of the closest reference point, searching locally when we know
        roughly where the car was a frame ago."""
        n = len(self.line)
        if hint is not None:
            w = max(2, int(LOCAL_WINDOW_M / self.spacing_m))
            best, bd = None, 1e18
            for k in range(hint - w, hint + w + 1):
                i = k % n
                p = self.line[i]
                d = (p[0] - x) ** 2 + (p[1] - y) ** 2 + (p[2] - z) ** 2
                if d < bd:
                    best, bd = i, d
            if bd <= MAX_OFFSET_M ** 2:
                return best, math.sqrt(bd)

        cx, cz = int(x // CELL_M), int(z // CELL_M)
        best, bd = None, 1e18
        for gx in (cx - 1, cx, cx + 1):
            for gz in (cz - 1, cz, cz + 1):
                for i in self._grid.get((gx, gz), ()):
                    p = self.line[i]
                    d = (p[0] - x) ** 2 + (p[1] - y) ** 2 + (p[2] - z) ** 2
                    if d < bd:
                        best, bd = i, d
        if best is None:
            for i, p in enumerate(self.line):
                d = (p[0] - x) ** 2 + (p[1] - y) ** 2 + (p[2] - z) ** 2
                if d < bd:
                    best, bd = i, d
        return best, math.sqrt(bd)

    def locate(self, x, y, z, hint=None):
        """turn a world position into a position along the lap. returns None if
        the car is nowhere near this track -- wrong track, or in the pits on a
        layout the reference lap never visited."""
        i, raw = self._nearest(x, y, z, hint)
        if i is None or raw > MAX_OFFSET_M:
            return None

        # refine between the two neighbouring points so resolution is not
        # limited by the line spacing.
        n = len(self.line)
        best_d, best_off = i * self.spacing_m, raw
        for j in (i - 1, i + 1):
            a, b = self.line[i], self.line[j % n]
            vx, vy, vz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
            L2 = vx * vx + vy * vy + vz * vz
            if L2 == 0:
                continue
            t = ((x - a[0]) * vx + (y - a[1]) * vy + (z - a[2]) * vz) / L2
            if not 0.0 <= t <= 1.0:
                continue
            px, py, pz = a[0] + t * vx, a[1] + t * vy, a[2] + t * vz
            off = math.dist((x, y, z), (px, py, pz))
            if off < best_off:
                step = self.spacing_m * (t if j > i else -t)
                best_d, best_off = (i * self.spacing_m + step) % self.length_m, off

        s = self.sector_at(best_d)
        lo = 0.0 if s == 1 else self.splits_m[s - 2]
        hi = self.splits_m[s - 1]
        return Position(
            dist_m=best_d,
            frac=best_d / self.length_m,
            sector=s,
            sector_frac=0.0 if hi == lo else (best_d - lo) / (hi - lo),
            offset_m=best_off,
            to_split_m=hi - best_d,
            index=i,
        )

    def sector_at(self, dist_m):
        """1-based sector containing a distance along the lap."""
        return min(bisect_right(self.splits_m[:-1], dist_m) + 1, self.sectors)

    def boundary_m(self, sector):
        """distance along the lap at which `sector` ends."""
        return self.splits_m[sector - 1]


class SectorMap:
    """every calibrated track."""

    def __init__(self, payload):
        self.step_m = payload.get("step_m")
        self.tracks = {k: Track(k, v) for k, v in payload["tracks"].items()}

    @classmethod
    def load(cls, path=MAP_FILE):
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(
                f"{p} is missing. run: python -m gt7endurance.tools.sector_build")
        return cls(json.loads(p.read_text()))

    def __len__(self):
        return len(self.tracks)

    def __iter__(self):
        return iter(self.tracks.values())

    def get(self, name):
        """look a track up by its gt7 name, in any capitalisation or spacing."""
        return self.tracks.get(name if name in self.tracks else slugify(name))

    def identify(self, points, min_points=20):
        """work out which calibrated track a run of positions belongs to.

        gt7 sends no course id, so the path is the only clue. a reverse layout
        is the same tarmac as its forward twin, so position alone cannot tell
        them apart -- which way the car is travelling along the line can, and
        does the same job for the pit straight of a long/short pair.

        returns a Match, or None if nothing fits. a thin `margin` means two
        calibrated layouts both explain the path and the dashboard should ask
        rather than guess."""
        pts = list(points)[-900:]
        if len(pts) < min_points:
            return None

        # consecutive pairs, so each probe carries a direction of travel
        stride = max(1, len(pts) // 40)
        probes = [(pts[i], pts[i + 1]) for i in range(0, len(pts) - 1, stride)]
        probes = [(a, b) for a, b in probes if math.dist(a, b) > 1e-6]
        if len(probes) < 5:
            return None

        scored = []
        for t in self.tracks.values():
            n = len(t.line)
            offs, agree = [], 0
            for a, b in probes:
                i, d = t._nearest(a[0], a[1], a[2], None)
                if i is None or d > MAX_OFFSET_M:
                    break
                offs.append(d)
                p, q = t.line[i], t.line[(i + 1) % n]
                dot = sum((q[k] - p[k]) * (b[k] - a[k]) for k in range(3))
                agree += dot > 0
            if len(offs) < len(probes):
                continue
            forward = agree / len(probes)
            if forward < 0.75:              # driving the layout backwards
                continue
            mean = sum(offs) / len(offs)
            if mean > MATCH_OFFSET_M:       # near this line, but not on this track
                continue
            scored.append((mean, t, forward))

        if not scored:
            return None
        scored.sort(key=lambda r: r[0])
        best_off = scored[0][0]
        close = [r for r in scored if r[0] - best_off <= TIE_M]

        # layouts that fit equally well are nested: watkins glen short is a
        # piece of long, grand valley south a piece of highway 1. a car on the
        # long layout would have left the short line and been rejected, so
        # when both still fit, the shorter one is the honest answer. if the
        # driver really is on the longer layout the next corner says so, and
        # LiveSession keeps asking until the answer stops changing.
        close.sort(key=lambda r: r[1].length_m)
        off, track, forward = close[0]
        rest = [r for r in scored if r[1] is not track]
        runner = rest[0][0] if rest else None
        tied = (track.name,) + tuple(t.name for _o, t, _f in close if t is not track)
        return Match(track=track, offset_m=off, forward=forward,
                     runner_up=rest[0][1].name if rest else None,
                     margin_m=None if runner is None else runner - off,
                     tied=tied)


class SectorTimer:
    """feed it telemetry frames, it gives back splits and completed laps.

    everything is measured on one monotonic clock that keeps running across the
    start/finish line, so a sector time is just a difference on that clock and
    the lap rollover needs no special case. boundary crossings are interpolated
    between frames rather than rounded to the 1/60 s packet interval."""

    #: a lap clock jumping back by more than this means a new lap or a restart
    RESET_S = 0.5

    def __init__(self, track):
        self.track = track
        self.lap = 0
        self.best_sectors = [None] * track.sectors
        self.laps = []

        self.position = None     # last Position, for the dashboard to draw
        self._hint = None
        self._prev = None        # (lap_time_s, dist_m)
        self._clock = 0.0        # keeps running across the line
        self._dt = 1.0 / 60.0    # measured frame interval
        self._sector = None
        self._opened = 0.0       # clock reading when the current sector began
        self._current = []
        self._dirty = False      # the lap in progress is missing something
        self._anchored = False   # the open boundary of this sector was seen
        self._lap_opened = 0.0   # clock reading at the start/finish line

    @property
    def theoretical_best_s(self):
        """the lap you would have if every sector were your best."""
        if any(s is None for s in self.best_sectors):
            return None
        return sum(self.best_sectors)

    @property
    def current_sectors(self):
        """sectors banked so far on the lap in progress."""
        return list(self._current)

    def invalidate(self):
        """the lap in progress can no longer be trusted.

        gt7 stops sending a live lap clock when it invalidates a lap for track
        limits, while still sending position. without this the clock silently
        stalls: the car keeps moving, the elapsed time does not, and the
        sector that was running comes out short. it then sets a bogus personal
        best and becomes the reference every later lap is measured against."""
        self._dirty = True

    def update(self, lap_time_s, x, y, z, last_lap_s=None):
        """one telemetry frame. returns a list of events, usually empty.

        pass `last_lap_s` (gt7 packet offset 0x7C, in seconds) if you have it.
        the frame after the line carries the finished lap time to the
        millisecond, which pins the final split far better than interpolating
        across a frame whose length we can only estimate."""
        pos = self.track.locate(x, y, z, self._hint)
        if pos is None:
            self.position = None
            self._hint = None
            self._dirty = True
            return []
        self.position = pos
        self._hint = pos.index

        if self._prev is None:
            self._begin(pos, lap_time_s)
            return []

        at_line = min(pos.dist_m, self.track.length_m - pos.dist_m)

        prev_t, prev_d = self._prev
        crossed_line = lap_time_s < prev_t - self.RESET_S

        if crossed_line:
            # the line was crossed lap_time_s ago, somewhere inside this frame
            step = self._dt
            at = self._clock + max(0.0, step - lap_time_s)
            if last_lap_s and last_lap_s > 0:
                # gt7 just told us exactly how long that lap was
                at = self._lap_opened + last_lap_s
        else:
            step = lap_time_s - prev_t
            if 0.0 < step < 0.5:
                self._dt = step
            at = None

        events = []

        # interior boundaries passed since the last frame
        if not crossed_line:
            moved = (pos.dist_m - prev_d) % self.track.length_m
            s = self._sector
            while s is not None and s < pos.sector:
                b = self.track.boundary_m(s)
                gone = (b - prev_d) % self.track.length_m
                f = 0.0 if moved <= 0 else min(1.0, gone / moved)
                events += self._close(s, self._clock + f * step)
                s += 1
            self._sector = pos.sector

        self._clock += step

        if crossed_line:
            if at_line > 100.0 or self._sector is None:
                # clock reset away from the line: a session restart, not a lap
                self._current, self._dirty = [], False
                self._sector, self._opened = pos.sector, self._clock
                self._lap_opened = self._clock
            else:
                events += self._close(self.track.sectors, at)
                events += self._finish()
                self._sector = pos.sector
                self._lap_opened = at

        self._prev = (lap_time_s, pos.dist_m)
        return events

    def _begin(self, pos, lap_time_s):
        # anchor the clock to gt7's own lap clock, so the first sector is
        # measured from the line and not from whenever the feed came up
        self._clock = lap_time_s
        # a frame taken right at the line can land either side of it, so judge
        # by distance to the line rather than by which sector it reports
        at_line = min(pos.dist_m, self.track.length_m - pos.dist_m)
        on_the_line = at_line <= 50.0 and lap_time_s < 5.0
        self._sector = 1 if on_the_line else pos.sector
        self._opened = 0.0 if on_the_line else self._clock
        self._dirty = not on_the_line
        self._anchored = on_the_line
        self._lap_opened = 0.0 if on_the_line else self._clock
        self._prev = (lap_time_s, pos.dist_m)

    def _close(self, sector, at):
        """bank the sector that ends at clock reading `at`.

        a sector whose opening boundary was never seen -- the feed came up
        mid-lap, or the car went off the line -- is thrown away rather than
        reported, so a half-sector can never become a personal best."""
        t = at - self._opened
        self._opened = at
        if not self._anchored:
            self._anchored = True
            self._dirty = True
            return []
        if t <= 0:
            self._dirty = True
            return []
        # a sector from a lap gt7 threw away is still worth showing, but it
        # must never become a personal best
        best = (not self._dirty
                and (self.best_sectors[sector - 1] is None
                     or t < self.best_sectors[sector - 1]))
        if best:
            self.best_sectors[sector - 1] = t
        self._current.append(t)
        return [Split(lap=self.lap + 1, sector=sector, time_s=t,
                      at_lap_time_s=at, best=best)]

    def _finish(self):
        sectors, self._current = list(self._current), []
        if not sectors:
            self._dirty = False
            return []
        self.lap += 1
        lap = LapDone(lap=self.lap, time_s=sum(sectors), sectors=sectors,
                      complete=not self._dirty and len(sectors) == self.track.sectors)
        self.laps.append(lap)
        self._dirty = False
        return [lap]


# -- replay demo -------------------------------------------------------------
def _demo(path):
    """replay a tools/sector_capture.py csv and print what a dashboard would show."""
    import csv as _csv

    smap = SectorMap.load()
    rows = []
    with open(path) as f:
        for r in _csv.DictReader(f):
            if r["lap_time_s"]:
                rows.append((int(r["packet_id"]), float(r["lap_time_s"]),
                             float(r["x"]), float(r["y"]), float(r["z"]),
                             float(r["last_lap_s"] or 0) or None))
    rows.sort()

    m = smap.identify([(x, y, z) for _p, _t, x, y, z, _l in rows[:600]])
    if m is None:
        print("no calibrated track matches this capture")
        return 1
    print(f"track: {m}")
    if not m.certain:
        print(f"  ambiguous, shares tarmac with: {', '.join(m.tied[1:])}")
    track = m.track
    print(f"  {track.sectors} sectors over {track.length_m:.0f} m\n")

    timer = SectorTimer(track)
    last_print = -1.0
    for _p, lt, x, y, z, ll in rows:
        for ev in timer.update(lt, x, y, z, ll):
            print(f"  {ev}")
        pos = timer.position
        if pos and lt - last_print >= 5.0:
            last_print = lt
            print(f"    {lt:7.2f}s  S{pos.sector}  "
                  f"{pos.dist_m:6.0f} m ({pos.frac*100:4.1f}%)  "
                  f"next split in {pos.to_split_m:5.0f} m  "
                  f"off line {pos.offset_m:4.1f} m")

    tb = timer.theoretical_best_s
    print(f"\nbest sectors: "
          f"{' '.join('-' if s is None else f'{s:.3f}' for s in timer.best_sectors)}")
    if tb:
        print(f"theoretical best lap: {tb:.3f}s")
    return 0


if __name__ == "__main__":
    import sys
    if len(sys.argv) != 2:
        print(__doc__.strip())
        print("\nreplay a capture:\n    python -m gt7endurance.sectors.map <capture.csv>")
        sys.exit(2)
    sys.exit(_demo(sys.argv[1]))
