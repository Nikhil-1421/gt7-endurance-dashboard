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
from gt7endurance.calc.stops import SetPace, set_pace

POSITIONS = ("front_left", "front_right", "rear_left", "rear_right")
PIT = "pit"
TELEMETRY = "telemetry"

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


# why a set nobody entered holds the compound it does
ONLY = "only"       # the one compound the race allows
OTHER = "other"     # two are allowed and the car was on the other one
SAME = "same"       # nothing settles it: taken to be what came off, and asked about
LEFT = "left"       # asked about and left as it was taken to be


def assumed(usable: tuple, before: str | None) -> tuple[str, str] | None:
    """what a tyre change with nothing said about it is taken to be, and why.

    usable is the compounds the race allows, empty when none were given; before is
    what came off, when that is known. with one compound allowed it is that one.
    with two, and the car on one of them, a change is taken to be to the other,
    since a stop for the same again is the rarer thing. otherwise it is taken to
    be what came off, which is a guess to be asked about. with nothing known of
    what came off there is nothing to take it to be.
    """
    if len(usable) == 1:
        return usable[0], ONLY
    if len(usable) == 2 and before in usable:
        return next(code for code in usable if code != before), OTHER
    if before is not None:
        return before, SAME
    return None


# why a stop is, or is not, for tyres
REQUIRED = "required"   # the race's rules have a compound still to be used
WORN = "worn"           # the set on the car is not meant to last to the flag
REACHES = "reaches"     # it is
NOT_SAID = "not said"   # nobody has said how long a set lasts, or what is on the car


def to_fit(required_left: tuple | None, last_lap: int | None, final_lap: int | None,
           usable: tuple = ()) -> tuple[tuple, str]:
    """what to fit at a stop, as compounds, and why; no compounds where none can be named.

    a compound the rules still want comes first. otherwise it is the laps the
    driver gave the set on the car against the laps to the flag. a worn set names a
    compound only where the race allows a single one: which of several is the
    driver's to say.
    """
    if required_left:
        return tuple(required_left), REQUIRED
    if last_lap is None or final_lap is None:
        return (), NOT_SAID
    if last_lap >= final_lap:
        return (), REACHES
    return (usable if len(usable) == 1 else ()), WORN


def fitted(sets, run: int, lap_number: int):
    """the set a lap was run on: the latest one fitted at or before it in the same run.

    a set does not carry over into a new run, because a restarted game session
    starts on tyres nobody has entered.
    """
    earlier = [s for s in sets if s.run == run and s.from_lap <= lap_number]
    return max(earlier, key=lambda s: s.from_lap, default=None)


def compound_on(sets, run: int, lap_number: int) -> str | None:
    """the compound a lap was run on, as far as anything was said; None before anything was.

    unlike a set, a compound does carry over into a new run: with no change said, the car
    is taken to be on what it was on.
    """
    earlier = [s for s in sets if (s.run, s.from_lap) <= (run, lap_number)]
    on = max(earlier, key=lambda s: (s.run, s.from_lap), default=None)
    return None if on is None else on.compound


def change_laps(sets) -> set[tuple[int, int]]:
    """laps a tyre change spoils for pace: the first lap on a new set and the lap before it.

    one of the two holds the stop itself and the other the drive into or out
    of the pits. which is which depends on where the pit box is, so both are
    left out. a set fitted from lap 1 is the start, not a change.
    """
    spoiled = set()
    for tyre_set in sets:
        if tyre_set.from_lap > 1:
            spoiled.update({(tyre_set.run, tyre_set.from_lap - 1),
                            (tyre_set.run, tyre_set.from_lap)})
    return spoiled


def stop_first_laps(sets, stops=()) -> set[tuple[int, int]]:
    """the first lap after each pit stop known of, as (run, lap).

    a stop is known either because the driver entered new tyres from a lap or
    because one was seen in telemetry.
    """
    first = {(s.run, s.from_lap) for s in sets if s.from_lap > 1}
    first.update((s.run, s.lap_number) for s in stops
                 if s.source == TELEMETRY and s.run is not None and s.lap_number is not None
                 and s.lap_number > 1)
    return first


def spoiled_laps(sets, stops=()) -> set[tuple[int, int]]:
    """laps a pit stop spoils for pace: the first lap after it and the lap before that."""
    spoiled = set()
    for run, lap in stop_first_laps(sets, stops):
        spoiled.update({(run, lap - 1), (run, lap)})
    return spoiled


def pace_laps(laps, sets, stops=()) -> list[PaceLap]:
    """laps as the pace figures see them, with the laps at a pit stop counted as pit laps."""
    spoiled = spoiled_laps(sets, stops)
    return [
        PaceLap(l.run, l.lap_number, l.duration_ms,
                PIT if l.kind == pace_calc.NORMAL and (l.run, l.lap_number) in spoiled
                else l.kind, l.excluded, l.barred)
        for l in laps
    ]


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
    # how pace has moved over the set
    pace: SetPace


def summarise_sets(sets, laps, stops=()) -> list[SetSummary]:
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
        counted = pace_calc.eligible(pace_laps(mine, ordered, stops))
        pace = pace_calc.summarise(counted, 1)
        whole = [l.tyre_temps for l in mine if l.tyre_temps and l.tyre_temps["complete"]]
        samples = sum(t["samples"] for t in whole)
        temps = None
        if samples:
            temps = tuple(sum(t["average"][i] * t["samples"] for t in whole) / samples
                          for i in range(4))
        summaries.append(SetSummary(
            tyre_set, len(mine), pace.eligible_laps, pace.overall_ms, pace.fastest_ms, temps,
            len(whole), set_pace([(l.lap_number, l.duration_ms) for l in counted])))
    return summaries
