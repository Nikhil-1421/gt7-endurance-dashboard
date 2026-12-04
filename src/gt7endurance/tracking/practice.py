"""what practice and qualifying sessions are for: stints by compound, and runs.

practice: the driver says which compound is on, each run or set of tyres is a
stint, and the stints on a compound together say how long it lasts before
time is lost lap after lap. the driver decides; this only suggests. what a
practice session found can then start a race off: tyre life, the fuel a lap
uses and a lap time to expect.

qualifying: runs of an out lap and timed laps, and the best lap of them.
"""

from dataclasses import dataclass
from fractions import Fraction

from gt7endurance.calc import pace as pace_calc
from gt7endurance.calc.stint import practice_life
from gt7endurance.calc.stops import FuelLap, fuel_use
from gt7endurance.tracking import tyres as tyre_rules


@dataclass(frozen=True)
class StintFinding:
    run: int
    from_lap: int
    compound: str | None
    current: bool
    laps: int
    # laps that count towards pace: timed, whole, not at a stop
    counted: int
    best_ms: int | None
    average_ms: Fraction | None
    fading_since: int | None
    fading_by: str | None
    drop: Fraction | None
    fuel_per_lap: float | None


@dataclass(frozen=True)
class CompoundFinding:
    compound: str
    stints: int
    laps: int
    longest: int
    best_ms: int | None
    # the middle lap time of those that count: what a lap on it can be expected to take
    pace_ms: int | None
    # the laps before the fade, for each stint that faded
    useful: tuple[int, ...]
    # a stint length and why: "fading" or "no fade yet", where the stints say anything
    suggested: tuple[int, str] | None
    fuel_per_lap: float | None


@dataclass(frozen=True)
class Findings:
    stints: tuple[StintFinding, ...]
    compounds: tuple[CompoundFinding, ...]
    laps: int
    fuel_per_lap: float | None


def _middle(values: list[int]) -> int | None:
    ordered = sorted(values)
    return ordered[(len(ordered) - 1) // 2] if ordered else None


def _fuel(laps) -> float | None:
    """litres a lap over these laps, which are one stint's or one compound's."""
    use = fuel_use([FuelLap(l.run, l.lap_number, l.fuel_level, l.kind, l.excluded) for l in laps],
                   max(len(laps), 1))
    return use.per_lap


def findings(tracker) -> Findings:
    """what the stints of a session say, stint by stint and compound by compound."""
    sets = tracker.store.tyre_sets(tracker.session_id)
    stops = tracker.store.pit_stops(tracker.session_id)
    stints, on_compound = [], {}
    every = []
    for stint in tracker.stints():
        if not stint.laps and not stint.current:
            continue
        counted = pace_calc.eligible(tyre_rules.pace_laps(stint.laps, sets, stops))
        times = [lap.duration_ms for lap in counted]
        stints.append(StintFinding(
            stint.run, stint.from_lap, stint.compound, stint.current, len(stint.laps), len(times),
            min(times, default=None), Fraction(sum(times), len(times)) if times else None,
            stint.delta.fading_since, stint.delta.fading_by, stint.delta.drop, _fuel(stint.laps)))
        every.extend(stint.laps)
        if stint.compound is not None:
            on_compound.setdefault(stint.compound, []).append((stint, times))

    compounds = []
    for code in tyre_rules.COMPOUNDS:
        mine = on_compound.get(code)
        if not mine:
            continue
        times = [ms for _, stint_times in mine for ms in stint_times]
        fades = [(len(stint.laps), stint.delta.fading_since) for stint, _ in mine]
        per_lap = [fuel for fuel in (_fuel(stint.laps) for stint, _ in mine) if fuel is not None]
        compounds.append(CompoundFinding(
            code, len(mine), sum(len(stint.laps) for stint, _ in mine),
            max(len(stint.laps) for stint, _ in mine), min(times, default=None), _middle(times),
            tuple(sorted(max(1, since - 1) for _, since in fades if since is not None)),
            practice_life(fades), sum(per_lap) / len(per_lap) if per_lap else None))
    return Findings(tuple(stints), tuple(compounds), len(every), _fuel(every))


def starting_figures(found: Findings, compound: str | None = None) -> dict:
    """what a practice session offers a race: tyre life, fuel a lap, a lap time to expect.

    the lap time is the one on the compound the race starts on when that was
    practised, otherwise on the compound with the most laps.
    """
    timed = [c for c in found.compounds if c.pace_ms is not None]
    chosen = next((c for c in timed if c.compound == compound), None) \
        or max(timed, key=lambda c: c.laps, default=None)
    return {
        "tyre_life": {c.compound: c.suggested[0] for c in found.compounds if c.suggested},
        "fuel_per_lap": None if found.fuel_per_lap is None else round(found.fuel_per_lap, 3),
        "expected_lap_ms": None if chosen is None else chosen.pace_ms,
        "expected_on": None if chosen is None else chosen.compound,
    }


@dataclass(frozen=True)
class RunLap:
    lap_id: int
    number: int
    ms: int | None
    # the first lap of a run, driven out of the pits
    out: bool
    counts: bool


@dataclass(frozen=True)
class Run:
    run: int
    compound: str | None
    laps: tuple[RunLap, ...]
    best_ms: int | None


@dataclass(frozen=True)
class Qualifying:
    runs: tuple[Run, ...]
    # the best lap that counts, as (run, lap number, ms, lap id)
    best: tuple[int, int, int, int] | None


def qualifying(laps, sets, stops, current_run: int) -> Qualifying:
    """the laps of a qualifying session run by run, and the best of them."""
    counted = {(l.run, l.lap_number) for l in pace_calc.eligible(
        tyre_rules.pace_laps(laps, sets, stops))}
    runs = []
    best = None
    for run in sorted({lap.run for lap in laps} | {current_run}):
        mine = [RunLap(lap.id, lap.lap_number, lap.duration_ms, lap.lap_number == 1,
                       (lap.run, lap.lap_number) in counted) for lap in laps if lap.run == run]
        times = [lap.ms for lap in mine if lap.counts]
        tyre_set = tyre_rules.fitted(sets, run, max((lap.number for lap in mine), default=1))
        runs.append(Run(run, None if tyre_set is None else tyre_set.compound, tuple(mine),
                        min(times, default=None)))
        for lap in mine:
            if lap.counts and (best is None or lap.ms < best[2]):
                best = (run, lap.number, lap.ms, lap.lap_id)
    return Qualifying(tuple(runs), best)
