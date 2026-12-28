"""fuel range, tyre life and the next stop.

telemetry gives the fuel level but not the fuel used per lap, and nothing at
all about tyre wear. so everything here is an estimate: fuel use is averaged
from the level at the end of each lap, and tyre life is a number of laps the
driver enters, set against the pace actually recorded on the set.
"""

import math
from dataclasses import dataclass
from fractions import Fraction

from gt7endurance.calc.prediction import RaceState, predict

NORMAL = "normal"
DROP_WINDOW = 3


@dataclass(frozen=True)
class FuelLap:
    run: int
    lap_number: int
    # level when the lap was completed
    fuel_level: float | None
    kind: str = NORMAL
    excluded: bool = False


@dataclass(frozen=True)
class FuelUse:
    per_lap: float | None
    laps_used: int
    lowest: float | None
    highest: float | None
    # laps during which the level went up
    refuelled_on: tuple[tuple[int, int], ...]


def fuel_use(laps, window: int) -> FuelUse:
    """average fuel used over the last `window` laps that can be measured.

    a lap's use is the level at the end of the lap before it minus its own.
    laps that are not normal or are excluded are left out, and so is a lap
    during which the level rose, since the car was refuelled on it.
    """
    used, refuelled = [], []
    for before, lap in zip(laps, laps[1:]):
        if (before.run, before.lap_number + 1) != (lap.run, lap.lap_number):
            continue
        if before.fuel_level is None or lap.fuel_level is None:
            continue
        burned = before.fuel_level - lap.fuel_level
        if burned < 0:
            refuelled.append((lap.run, lap.lap_number))
        elif lap.kind == NORMAL and not lap.excluded:
            used.append(burned)
    recent = used[-window:]
    per_lap = sum(recent) / len(recent) if recent else None
    if per_lap is not None and per_lap <= 0:
        per_lap = None
    return FuelUse(per_lap, len(recent) if per_lap is not None else 0,
                   min(recent) if per_lap is not None else None,
                   max(recent) if per_lap is not None else None, tuple(refuelled))


@dataclass(frozen=True)
class FuelRange:
    laps_in_tank: float
    # the last lap that can be completed on what is in the tank
    last_lap: int
    needed_to_flag: float | None
    short_by: float | None
    # refuelling stops needed at least, each taken as a full tank
    stops: int | None
    # the use per lap that would just reach the flag on what is in the tank
    target_per_lap: float | None = None
    # what the flag needs if the race runs one lap longer than projected
    needed_one_more: float | None = None


def fuel_range(fuel_now: float, capacity: float, per_lap: float | None, lap_in_progress: int,
               lap_fraction: float | None, laps_to_go: int | None) -> FuelRange | None:
    """how far the fuel in the tank goes, and what the rest of the race needs.

    lap_fraction is how much of the lap in progress is already driven. when it
    is unknown the whole lap is taken as still to drive, which errs towards
    stopping early. laps_to_go counts the lap in progress.
    """
    if per_lap is None or per_lap <= 0:
        return None
    done = 0.0 if lap_fraction is None else min(max(lap_fraction, 0.0), 1.0)
    laps_in_tank = fuel_now / per_lap
    last_lap = lap_in_progress + math.floor(laps_in_tank - (1 - done))
    needed = short_by = stops = target = one_more = None
    if laps_to_go is not None:
        needed = max(0.0, per_lap * (laps_to_go - done))
        short_by = max(0.0, needed - fuel_now)
        one_more = max(0.0, per_lap * (laps_to_go + 1 - done))
        if laps_to_go - done > 0:
            target = fuel_now / (laps_to_go - done)
        if capacity > 0:
            stops = math.ceil(short_by / capacity)
    return FuelRange(laps_in_tank, last_lap, needed, short_by, stops, target, one_more)


@dataclass(frozen=True)
class StopFuel:
    """what a stop is for, as far as fuel goes."""

    # litres to leave the pits with: what the rest of the race takes, or a full tank
    leave_with: float
    # litres to put in to have that; 0 with enough on board
    add: float
    # what is on board at the stop
    tank: float
    reaches_flag: bool
    # refuelling stops still to come after this one, each taken as a full tank
    stops_after: int
    # litres to leave with for one lap more than projected; None when no tank holds it
    one_more: float | None


def stop_fuel(fuel_now: float, capacity: float, per_lap: float | None, laps_to_go: int | None,
              lap_fraction: float | None, in_pits: bool) -> StopFuel | None:
    """the fuel to leave the pits with, stopping now or at the end of this lap.

    laps_to_go counts the lap in progress. in the pits the stop is where the car
    is. on the track it is a lap's end away, with the fuel this lap will still
    burn gone. None when there is no lap to drive after the stop, or nothing to
    work it out from.
    """
    if per_lap is None or per_lap <= 0 or laps_to_go is None or capacity <= 0:
        return None
    done = 0.0 if lap_fraction is None else min(max(lap_fraction, 0.0), 1.0)
    laps = laps_to_go - (done if in_pits else 1)
    tank = fuel_now if in_pits else max(0.0, fuel_now - per_lap * (1 - done))
    if laps <= 0:
        return None
    needed = per_lap * laps
    leave = min(needed, capacity)
    more = needed + per_lap
    return StopFuel(leave, max(0.0, leave - tank), tank, needed <= capacity,
                    math.ceil(max(0.0, needed - capacity) / capacity),
                    more if more <= capacity else None)


@dataclass(frozen=True)
class SetPace:
    # best average of DROP_WINDOW counted laps in a row on the set
    best_ms: Fraction | None
    # average of the last DROP_WINDOW counted laps on the set
    recent_ms: Fraction | None
    drop_ms: Fraction | None
    # least-squares slope of lap time against laps on the set
    trend_ms_per_lap: Fraction | None
    laps: int


def set_pace(laps: list[tuple[int, int]]) -> SetPace:
    """how pace on one set of tyres has moved, from (lap number, lap time) of its counted laps.

    nothing is reported until there is one lap more than the window, because
    with fewer the recent laps are the best laps.
    """
    count = len(laps)
    if count <= DROP_WINDOW:
        return SetPace(None, None, None, None, count)
    times = [ms for _, ms in laps]
    windows = [Fraction(sum(times[i:i + DROP_WINDOW]), DROP_WINDOW)
               for i in range(count - DROP_WINDOW + 1)]
    best, recent = min(windows), windows[-1]

    mean_lap = Fraction(sum(number for number, _ in laps), count)
    mean_time = Fraction(sum(times), count)
    spread = sum((number - mean_lap) ** 2 for number, _ in laps)
    trend = None
    if spread:
        trend = sum((number - mean_lap) * (ms - mean_time) for number, ms in laps) / spread
    return SetPace(best, recent, recent - best, trend, count)


@dataclass(frozen=True)
class TyreRange:
    life_laps: int
    # the last lap the set is meant to do
    last_lap: int
    # laps still to do on it after the lap in progress; negative once past its life
    laps_after_this: int
    # tyre changes needed before the flag if every later set lasts as long
    stops: int | None


def tyre_range(from_lap: int, life_laps: int, lap_in_progress: int,
               final_lap: int | None) -> TyreRange:
    last_lap = from_lap + life_laps - 1
    stops = None
    if final_lap is not None:
        stops = max(0, math.ceil((final_lap - last_lap) / life_laps))
    return TyreRange(life_laps, last_lap, last_lap - lap_in_progress, stops)


@dataclass(frozen=True)
class NextStop:
    # pit at the end of this lap at the latest
    by_lap: int
    reason: str


def next_stop(fuel_last_lap: int | None, tyre_last_lap: int | None,
              final_lap: int | None, rule_stops: int = 0) -> NextStop | None:
    """the lap by which the car has to stop, and what for. None when nothing forces a stop.

    with no projected final lap, any known limit is reported. rule_stops is
    how many stops the race's rules still demand: each needs a lap of its own
    to end on, so the first of them can wait no longer than that many laps
    before the last.
    """
    limits = {"fuel": fuel_last_lap, "tyres": tyre_last_lap}
    if rule_stops > 0 and final_lap is not None:
        limits["the race rules"] = final_lap - rule_stops
    known = {reason: lap for reason, lap in limits.items() if lap is not None}
    if final_lap is not None:
        known = {reason: lap for reason, lap in known.items() if lap < final_lap}
    if not known:
        return None
    by_lap = min(known.values())
    reasons = [reason for reason, lap in known.items() if lap == by_lap]
    return NextStop(by_lap, " and ".join(reasons))


def stop_loss(laps, run: int, first_lap: int, window: int = 3) -> Fraction | None:
    """time one pit stop cost, from the two laps it touched.

    the stop is spread over the lap before `first_lap` and `first_lap` itself:
    one holds the stop and the other the drive into or out of the pits. the
    loss is their two times less a normal lap each, a normal lap being the
    average of up to `window` counted laps just before the stop for the first
    and just after it for the second. with counted laps on one side only,
    that side stands in for both. laps are PaceLap-like, with the stop's own
    laps not counted.
    """
    times = {l.lap_number: l.duration_ms for l in laps if l.run == run}
    into, out = times.get(first_lap - 1), times.get(first_lap)
    if into is None or out is None:
        return None
    counted = sorted((l.lap_number, l.duration_ms) for l in laps
                     if l.run == run and l.duration_ms is not None and l.kind == NORMAL
                     and not l.excluded)
    before = [ms for number, ms in counted if number < first_lap - 1][-window:]
    after = [ms for number, ms in counted if number > first_lap][:window]
    if not before and not after:
        return None
    before, after = before or after, after or before
    return into + out - Fraction(sum(before), len(before)) - Fraction(sum(after), len(after))


@dataclass(frozen=True)
class RaceFuel:
    laps: int
    fuel: float
    # a timed race: what one lap more than the pace gives would take, and the
    # average lap that lap more is driven under
    fuel_one_more: float | None = None
    one_more_under_ms: Fraction | None = None


def race_fuel(pace_ms, per_lap: float, race_ms: int | None = None,
              race_laps: int | None = None) -> RaceFuel:
    """the laps a race comes to and the fuel they take, before it is driven.

    a timed race is every lap begun before the time is up, each at the pace, with
    no time spent in the pits. time in the pits can only make it fewer laps, so
    the fuel is not understated.
    """
    if per_lap is None or per_lap <= 0:
        raise ValueError("fuel a lap must be more than nothing")
    if (race_ms is None) == (race_laps is None):
        raise ValueError("a race is a length of time or a number of laps, one of the two")
    if race_laps is not None:
        if race_laps < 1:
            raise ValueError("a race is at least one lap")
        return RaceFuel(race_laps, race_laps * per_lap)
    if race_ms <= 0:
        raise ValueError("a race lasts longer than no time")
    laps = predict(RaceState(race_ms, 0, 0), pace_ms).race_total_laps
    return RaceFuel(laps, laps * per_lap, (laps + 1) * per_lap, Fraction(race_ms, laps))
