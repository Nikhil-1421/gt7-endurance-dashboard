"""tyre surface temperatures over a lap, and the compound the driver says is fitted.

telemetry carries one surface temperature per tyre in every packet, in the
order front left, front right, rear left, rear right. it carries no core
temperature, wear or compound. per lap this keeps the average, the lowest
and the highest reading of each tyre.

the compound is entered by the driver: a set of tyres is a compound and the
lap it was fitted from. it is never worked out from telemetry.
"""

from dataclasses import dataclass
from fractions import Fraction

from gt7endurance.calc import pace as pace_calc
from gt7endurance.calc.pace import PaceLap

POSITIONS = ("front_left", "front_right", "rear_left", "rear_right")

COMPOUNDS = {
    "CH": "Comfort Hard",
    "CM": "Comfort Medium",
    "CS": "Comfort Soft",
    "SH": "Sports Hard",
    "SM": "Sports Medium",
    "SS": "Sports Soft",
    "RH": "Racing Hard",
    "RM": "Racing Medium",
    "RS": "Racing Soft",
    "IM": "Intermediate",
    "W": "Heavy Wet",
    "DIRT": "Dirt",
    "SNOW": "Snow",
}


@dataclass(frozen=True)
class LapTyreTemps:
    average: tuple[float, float, float, float]
    low: tuple[float, float, float, float]
    peak: tuple[float, float, float, float]
    samples: int
    complete: bool

    def as_dict(self) -> dict:
        return {
            "average": [round(v, 2) for v in self.average],
            "low": [round(v, 2) for v in self.low],
            "peak": [round(v, 2) for v in self.peak],
            "samples": self.samples,
            "complete": self.complete,
        }


class TyreAccumulator:
    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self._sums = [0.0, 0.0, 0.0, 0.0]
        self._low = [float("inf")] * 4
        self._peak = [float("-inf")] * 4
        self._samples = 0

    def add(self, temps) -> None:
        for i, value in enumerate(temps):
            self._sums[i] += value
            if value < self._low[i]:
                self._low[i] = value
            if value > self._peak[i]:
                self._peak[i] = value
        self._samples += 1

    def take(self, complete: bool) -> LapTyreTemps | None:
        """the figures gathered since the last reset, then start again.

        `complete` says whether every part of the lap was seen.
        """
        result = None
        if self._samples:
            result = LapTyreTemps(
                average=tuple(total / self._samples for total in self._sums),
                low=tuple(self._low),
                peak=tuple(self._peak),
                samples=self._samples,
                complete=complete,
            )
        self.reset()
        return result


def check_change(compound: str, from_lap: int, lap_in_progress: int) -> None:
    if compound not in COMPOUNDS:
        raise ValueError(f"compound must be one of {', '.join(COMPOUNDS)}")
    if not 1 <= from_lap <= lap_in_progress + 1:
        raise ValueError(f"tyres can be fitted from lap 1 to lap {lap_in_progress + 1}, "
                         f"not lap {from_lap}")


def lap_for_new_tyres(lap_in_progress: int, lap_fraction: float | None) -> int:
    """the first lap run on tyres picked now.

    tyres are changed either just before the finish line or just after it,
    depending on where the pit box is. past halfway round, the lap in progress
    is the one coming into the pits and the new tyres start with the next lap.
    before halfway, or when the position on the lap is unknown, they start
    with the lap in progress.
    """
    if lap_fraction is not None and lap_fraction >= 0.5:
        return lap_in_progress + 1
    return lap_in_progress


def fitted(sets, run: int, lap_number: int):
    """the set a lap was run on: the latest one fitted at or before it in the same run.

    a set does not carry over into a new run, because a restarted game session
    starts on tyres nobody has entered.
    """
    earlier = [s for s in sets if s.run == run and s.from_lap <= lap_number]
    return max(earlier, key=lambda s: s.from_lap, default=None)


@dataclass(frozen=True)
class SetSummary:
    tyre_set: object
    laps: int
    counted_laps: int
    average_ms: Fraction | None
    fastest_ms: int | None
    # mean surface temperature over every packet of the laps seen whole
    average_temps: tuple[float, float, float, float] | None
    temp_laps: int


def summarise_sets(sets, laps) -> list[SetSummary]:
    """what was recorded on each set, in the order the sets were fitted."""
    ordered = sorted(sets, key=lambda s: (s.run, s.from_lap))
    on_set = {s.id: [] for s in ordered}
    for lap in laps:
        tyre_set = fitted(ordered, lap.run, lap.lap_number)
        if tyre_set is not None:
            on_set[tyre_set.id].append(lap)

    summaries = []
    for tyre_set in ordered:
        mine = on_set[tyre_set.id]
        pace = pace_calc.summarise(
            [PaceLap(l.run, l.lap_number, l.duration_ms, l.kind, l.excluded) for l in mine], 1)
        whole = [l.tyre_temps for l in mine if l.tyre_temps and l.tyre_temps["complete"]]
        samples = sum(t["samples"] for t in whole)
        temps = None
        if samples:
            temps = tuple(sum(t["average"][i] * t["samples"] for t in whole) / samples
                          for i in range(4))
        summaries.append(SetSummary(tyre_set, len(mine), pace.eligible_laps, pace.overall_ms,
                                    pace.fastest_ms, temps, len(whole)))
    return summaries
