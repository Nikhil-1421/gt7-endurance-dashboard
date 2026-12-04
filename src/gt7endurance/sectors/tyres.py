"""
tyre condition from gt7 telemetry.

what gt7 actually sends, per wheel: temperature, rolling radius, rotation rate
and suspension travel. that is the whole list.

it does not send tyre pressure. gt7 does not model tyre pressure at all -- the
game's director has said so publicly -- so no tool can show it, and anything
that claims to is showing you a guess. this module works with the four
quantities that are real, and derives the rest openly:

  * slip ratio, from rolling radius x rotation rate against road speed. this
    is the measurement that matters most: it is what actually heats and
    scrubs a tyre, and it separates a hot tyre from an abused one.
  * thermal and slip STRESS, integrated over the stint. a rate, in units that
    only mean something relative to your own driving.
  * pace loss, per sector, measured against the driver's own early-stint
    reference. this is the one honest measure of degradation available, since
    it is the effect rather than a model of the cause.

read the stress as "what you are doing to the tyres" and the pace loss as
"what the tyres are doing back".
"""

import time
from collections import deque
from dataclasses import dataclass, field

WHEELS = ("FL", "FR", "RL", "RR")

#: gt7 reports tyre temperature in celsius. racing slicks work in roughly this
#: band; below it the tyre is cold and greasy, above it the surface goes off.
#: the window is deliberately broad because it varies by compound and gt7 does
#: not tell us the compound.
TEMP_COLD = 70.0
TEMP_HOT = 105.0

#: slip beyond this is spinning or locking rather than the few percent a tyre
#: needs to make grip
SLIP_WORKING = 0.08


def band(temp_c):
    """a word for a temperature, for colouring a readout."""
    if temp_c < TEMP_COLD:
        return "cold"
    if temp_c > TEMP_HOT:
        return "hot"
    return "ok"


@dataclass
class Corner:
    """live condition of one tyre."""
    wheel: str
    temp_c: float = 0.0
    slip: float = 0.0
    radius_m: float = 0.0
    surface_kmh: float = 0.0
    travel_m: float = 0.0
    surface: str = ""
    stress: float = 0.0          # integrated this stint, arbitrary units
    peak_temp_c: float = 0.0
    peak_slip: float = 0.0
    seconds_hot: float = 0.0
    seconds_sliding: float = 0.0

    @property
    def temp_band(self):
        return band(self.temp_c)

    @property
    def sliding(self):
        return abs(self.slip) > SLIP_WORKING

    @property
    def locking(self):
        return self.slip < -SLIP_WORKING

    @property
    def spinning(self):
        return self.slip > SLIP_WORKING


@dataclass
class StintLap:
    """one lap's worth of tyre summary, for the degradation trend."""
    lap: int
    lap_time_s: float
    sectors: list
    mean_temp_c: tuple
    peak_temp_c: tuple
    stress: tuple
    sliding_pct: float


class TyreMonitor:
    """tracks the tyres across a stint.

    a stint runs from leaving the pits to the next pit stop or session reset.
    nothing in the packet announces either, so the caller tells us with
    new_stint(); the live session calls it when the car is stationary in the
    pit area or the session restarts."""

    #: pace-loss baseline is the best of the first few laps of the stint
    BASELINE_LAPS = 3

    def __init__(self):
        self.corners = [Corner(w) for w in WHEELS]
        self.stint = 0
        self.stint_started = time.time()
        self.laps = []                 # StintLap, oldest first
        self.baseline_sectors = {}     # sector -> best time in the baseline laps
        self._last_t = None
        self._lap_temp_sum = [0.0] * 4
        self._lap_temp_n = 0
        self._lap_sliding = 0
        self._lap_samples = 0
        self._recent = deque(maxlen=120)   # ~2 s of slip, for a steady readout

    # -- live --------------------------------------------------------------
    def update(self, frame, now=None):
        """fold one telemetry frame into the tyre state."""
        now = time.time() if now is None else now
        dt = 0.0 if self._last_t is None else max(0.0, min(0.5, now - self._last_t))
        self._last_t = now

        slips = frame.slip_ratio
        surf = frame.tyre_surface_kmh
        self._lap_samples += 1
        sliding_now = False

        for k, c in enumerate(self.corners):
            c.temp_c = frame.tyre_temp_c[k]
            c.slip = slips[k]
            c.radius_m = frame.tyre_radius_m[k]
            c.surface_kmh = surf[k]
            c.travel_m = frame.suspension_m[k]
            c.surface = frame.surface[k] if k < len(frame.surface) else ""

            c.peak_temp_c = max(c.peak_temp_c, c.temp_c)
            c.peak_slip = max(c.peak_slip, abs(c.slip))

            # stress: heat above the working window, plus the energy the
            # contact patch is scrubbing away. both scaled to be O(1) per
            # second of hard use.
            over = max(0.0, c.temp_c - TEMP_HOT) / 25.0
            scrub = abs(c.slip) * (frame.speed_kmh / 200.0)
            c.stress += (over + scrub) * dt

            if c.temp_c > TEMP_HOT:
                c.seconds_hot += dt
            if c.sliding:
                c.seconds_sliding += dt
                sliding_now = True

            self._lap_temp_sum[k] += c.temp_c

        self._lap_temp_n += 1
        if sliding_now:
            self._lap_sliding += 1
        self._recent.append(max(abs(s) for s in slips))

    # -- readouts ----------------------------------------------------------
    @property
    def temps(self):
        return tuple(c.temp_c for c in self.corners)

    @property
    def slips(self):
        return tuple(c.slip for c in self.corners)

    @property
    def stress(self):
        return tuple(c.stress for c in self.corners)

    @property
    def front_rear_balance(self):
        """front mean minus rear mean, in celsius.

        hotter fronts means the car is being asked to turn more than the
        fronts want to; hotter rears usually means traction trouble."""
        t = self.temps
        return (t[0] + t[1]) / 2 - (t[2] + t[3]) / 2

    @property
    def left_right_balance(self):
        """left mean minus right mean, in celsius. a track with one dominant
        direction will show a standing bias here."""
        t = self.temps
        return (t[0] + t[2]) / 2 - (t[1] + t[3]) / 2

    @property
    def worst(self):
        """the corner working hardest right now."""
        return max(self.corners, key=lambda c: c.stress)

    @property
    def sliding_now(self):
        return bool(self._recent) and self._recent[-1] > SLIP_WORKING

    # -- stint -------------------------------------------------------------
    def new_stint(self):
        """fresh tyres: reset everything that accumulates."""
        self.stint += 1
        self.stint_started = time.time()
        self.laps = []
        self.baseline_sectors = {}
        for c in self.corners:
            c.stress = c.seconds_hot = c.seconds_sliding = 0.0
            c.peak_temp_c = c.peak_slip = 0.0
        self._reset_lap()

    def _reset_lap(self):
        self._lap_temp_sum = [0.0] * 4
        self._lap_temp_n = 0
        self._lap_sliding = 0
        self._lap_samples = 0

    def lap_done(self, lap_number, lap_time_s, sectors):
        """call when a lap completes. returns the StintLap just recorded."""
        n = max(1, self._lap_temp_n)
        rec = StintLap(
            lap=lap_number,
            lap_time_s=lap_time_s,
            sectors=list(sectors),
            mean_temp_c=tuple(s / n for s in self._lap_temp_sum),
            peak_temp_c=tuple(c.peak_temp_c for c in self.corners),
            stress=tuple(c.stress for c in self.corners),
            sliding_pct=100.0 * self._lap_sliding / max(1, self._lap_samples),
        )
        self.laps.append(rec)
        self._reset_lap()

        # the baseline is the best each sector went while the tyres were new
        if len(self.laps) <= self.BASELINE_LAPS:
            for k, t in enumerate(sectors, 1):
                cur = self.baseline_sectors.get(k)
                if cur is None or t < cur:
                    self.baseline_sectors[k] = t
        return rec

    def pace_loss(self, window=3):
        """seconds per lap lost since the tyres were new, and the same split
        by sector. the honest degradation number: it measures the effect
        rather than guessing at the cause.

        returns None until there is a baseline and at least one lap beyond it."""
        if not self.baseline_sectors or len(self.laps) <= self.BASELINE_LAPS:
            return None
        recent = self.laps[-window:]
        per_sector = {}
        for k, base in sorted(self.baseline_sectors.items()):
            vals = [l.sectors[k - 1] for l in recent if len(l.sectors) >= k]
            if vals:
                per_sector[k] = min(vals) - base
        if not per_sector:
            return None
        return {
            "total_s": sum(per_sector.values()),
            "by_sector": per_sector,
            "baseline_lap_s": sum(self.baseline_sectors.values()),
            "laps_on_tyres": len(self.laps),
        }
