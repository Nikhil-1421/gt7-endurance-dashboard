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
from gt7endurance.tracking.settings import SURFACE, describe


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
    # the lobby's rates and the car's settings the stint began under
    conditions: dict = None
    # laps of the stint on which those were changed; such a stint is not one thing, and is
    # left out of what its compound is said to do
    changed_on: tuple[int, ...] = ()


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
    # what these stints were driven under, and whether that is what is in force now
    conditions: dict = None
    current: bool = True


@dataclass(frozen=True)
class Findings:
    stints: tuple[StintFinding, ...]
    # a row for each compound under each set of conditions it was driven under, those in
    # force now first
    compounds: tuple[CompoundFinding, ...]
    laps: int
    fuel_per_lap: float | None
    # the conditions in force now
    conditions: dict = None


def _middle(values: list[int]) -> int | None:
    ordered = sorted(values)
    return ordered[(len(ordered) - 1) // 2] if ordered else None


def _fuel(laps) -> float | None:
    """litres a lap over these laps, which are one stint's or one compound's."""
    use = fuel_use([FuelLap(l.run, l.lap_number, l.fuel_level, l.kind, l.excluded) for l in laps],
                   max(len(laps), 1))
    return use.per_lap


def _key(conditions: dict) -> tuple:
    return tuple(sorted(conditions.items()))


def findings(tracker) -> Findings:
    """what the stints of a session say, stint by stint and compound by compound.

    stints driven under different conditions (the lobby's wear and fuel rates,
    the car's settings) are kept apart: a compound has a row for each.
    """
    sets = tracker.store.tyre_sets(tracker.session_id)
    stops = tracker.store.pit_stops(tracker.session_id)
    entries = tracker.store.conditions(tracker.session_id)
    now = tracker.conditions_now()
    stints, grouped = [], {}
    every, under_now = [], []
    for stint in tracker.stints():
        if not stint.laps and not stint.current:
            continue
        counted = pace_calc.eligible(tyre_rules.pace_laps(stint.laps, sets, stops))
        times = [lap.duration_ms for lap in counted]
        conditions = tracker.conditions_at(stint.run, stint.from_lap, entries)
        changed = tuple(sorted({
            e.from_lap for e in entries if e.run == stint.run and stint.from_lap < e.from_lap
            and (stint.until is None or e.from_lap < stint.until)}))
        stints.append(StintFinding(
            stint.run, stint.from_lap, stint.compound, stint.current, len(stint.laps), len(times),
            pace_calc.fastest(counted), Fraction(sum(times), len(times)) if times else None,
            stint.delta.fading_since, stint.delta.fading_by, stint.delta.drop, _fuel(stint.laps),
            conditions, changed))
        every.extend(stint.laps)
        if _key(conditions) == _key(now):
            under_now.extend(stint.laps)
        if stint.compound is not None and not changed:
            grouped.setdefault((stint.compound, _key(conditions)), []).append(
                (stint, times, conditions, pace_calc.fastest(counted)))

    compounds = []
    order = list(tyre_rules.COMPOUNDS)
    # those in force now first, then the rest in the order they were first driven
    for (code, key), mine in sorted(grouped.items(), key=lambda item: (
            item[0][1] != _key(now), order.index(item[0][0]))):
        times = [ms for _, stint_times, _, _ in mine for ms in stint_times]
        fades = [(len(stint.laps), stint.delta.fading_since) for stint, *_ in mine]
        per_lap = [fuel for fuel in (_fuel(stint.laps) for stint, *_ in mine)
                   if fuel is not None]
        compounds.append(CompoundFinding(
            code, len(mine), sum(len(stint.laps) for stint, *_ in mine),
            max(len(stint.laps) for stint, *_ in mine),
            min((best for *_, best in mine if best is not None), default=None),
            _middle(times),
            tuple(sorted(max(1, since - 1) for _, since in fades if since is not None)),
            practice_life(fades), sum(per_lap) / len(per_lap) if per_lap else None,
            mine[0][2], key == _key(now)))
    # the fuel a lap is what laps under the conditions now in force used, when there are any
    return Findings(tuple(stints), tuple(compounds), len(every),
                    _fuel(under_now) if _fuel(under_now) is not None else _fuel(every), now)


def starting_figures(found: Findings, compound: str | None = None,
                     lobby: dict | None = None) -> dict:
    """what a practice session offers a race: tyre life, fuel a lap, a lap time to expect.

    lobby is the race's own wear and fuel rates where they were entered, and
    whether its track is dry or wet: stints driven under other rates, or in
    the wet for a race in the dry, say nothing about it. stints driven before
    dry or wet was ever said are not taken to be either. without any of that,
    the stints under the conditions practice ended on are used. the lap time is the one on
    the compound the race starts on when that was practised, otherwise on the
    compound with the most laps.
    """
    lobby = {key: value for key, value in (lobby or {}).items() if value is not None}

    def fits(c: CompoundFinding) -> bool:
        if lobby:
            return all(c.conditions.get(key) == value
                       or (key == SURFACE and c.conditions.get(key) is None)
                       for key, value in lobby.items())
        return c.current

    usable = [c for c in found.compounds if fits(c)]
    by_compound = {}
    for c in usable:
        # the row under the conditions now in force is the one to go by, then the most laps
        best = by_compound.get(c.compound)
        if best is None or (c.current, c.laps) > (best.current, best.laps):
            by_compound[c.compound] = c
    chosen_from = list(by_compound.values())
    timed = [c for c in chosen_from if c.pace_ms is not None]
    chosen = next((c for c in timed if c.compound == compound), None) \
        or max(timed, key=lambda c: c.laps, default=None)
    fuel = [c.fuel_per_lap for c in chosen_from if c.fuel_per_lap is not None]
    return {
        "tyre_life": {c.compound: c.suggested[0] for c in chosen_from if c.suggested},
        "fuel_per_lap": round(sum(fuel) / len(fuel), 3) if fuel else None,
        "expected_lap_ms": None if chosen is None else chosen.pace_ms,
        "expected_on": None if chosen is None else chosen.compound,
        # what the stints used were driven under, in a few words; empty when nothing was said
        "conditions": describe(chosen_from[0].conditions) if chosen_from else "",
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
    # a lap that left the road is shown and is not the best of a run: it would not stand
    counted = {(l.run, l.lap_number) for l in pace_calc.eligible(
        tyre_rules.pace_laps(laps, sets, stops)) if not l.barred}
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
