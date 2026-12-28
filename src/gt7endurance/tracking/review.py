"""looking back at what was recorded: the sessions there are, and one session's laps.

everything here is read from storage. nothing is worked out that the session
did not already hold, and nothing is changed.
"""

import math
import statistics
from types import SimpleNamespace

from gt7endurance.calc import pace as pace_calc
from gt7endurance.calc.stops import race_fuel
from gt7endurance.storage.store import IMPORTED, RACE, Store
from gt7endurance.tracking import tyres as tyre_rules
from gt7endurance.tracking.session import WARM_UP_OVER, SessionTracker


def _laps(store: Store, session_id: int) -> list:
    """a session's laps beside what each counts as: a normal lap, the start, a lap out, a stop."""
    laps = store.laps(session_id)
    if store.session(session_id).config.mode == IMPORTED:
        # a lap brought in from a file is a whole lap, whatever its number: it was not the
        # start of anything here
        return [(lap, SimpleNamespace(kind=pace_calc.NORMAL)) for lap in laps]
    seen = tyre_rules.pace_laps(laps, store.tyre_sets(session_id), store.pit_stops(session_id))
    return list(zip(laps, seen))


def _counts(lap, seen) -> bool:
    return seen.kind == pace_calc.NORMAL and not lap.excluded and lap.duration_ms is not None


def _best(counted: list):
    """the fastest of the laps that count and did not leave the road."""
    return min((lap for lap in counted if not lap.barred),
               key=lambda lap: (lap.duration_ms, lap.id), default=None)


def is_warm_up(store: Store, stored) -> bool:
    """whether a session is laps with no race on, in a session that was not told what it is."""
    taken = store.last_event(stored.id, "taken_as")
    return stored.config.mode == RACE and taken is not None \
        and taken.payload.get("what") == "warm_up"


def named(store: Store, session_id: int) -> str | None:
    """practice or qualifying, where the driver called such laps that."""
    said = store.last_event(session_id, "named")
    return None if said is None else said.payload.get("as")


def _imported(store: Store, stored) -> dict | None:
    if stored.config.mode != IMPORTED:
        return None
    said = store.last_event(stored.id, "lap_imported")
    payload = {} if said is None else said.payload
    return {"file": payload.get("file") or "", "from": payload.get("from") or ""}


def summary(store: Store, stored, before_races: set[int] | None = None) -> dict:
    before_races = store.led_to(WARM_UP_OVER) if before_races is None else before_races
    laps = _laps(store, stored.id)
    counted = [lap for lap, seen in laps if _counts(lap, seen)]
    best = _best(counted)
    placed = [lap for lap, _ in laps if lap.position]
    return {
        "id": stored.id, "created_wall_ms": stored.created_wall_ms,
        "mode": stored.config.mode, "warm_up": is_warm_up(store, stored),
        # what the driver called such laps, and whether a race followed on from them
        "named": named(store, stored.id), "before_a_race": stored.id in before_races,
        # for a lap brought in from a file: the file, and who it says the lap is from
        "imported": _imported(store, stored),
        "car": stored.config.car or None, "car_code": stored.car_code,
        "track": stored.config.track or None, "track_id": stored.track_id,
        "race_laps": stored.config.race_laps, "duration_ms": stored.config.duration_ms,
        "ended": stored.clock.ended_elapsed_ms is not None,
        "laps": len(laps),
        "best_ms": None if best is None else best.duration_ms,
        "best_lap_id": None if best is None else best.id,
        # the place in the race as the last lap ended, where the game gave one
        "place": placed[-1].position if placed else None,
        "cars": placed[-1].cars if placed else None,
    }


def _fuel_used(laps: list) -> dict[int, float]:
    """the fuel each lap used, by lap id: the level as the lap before it ended less the level
    as it ended, in the same run. a lap with fuel put in during it, or with no lap before it,
    has no figure."""
    used, before = {}, None
    for lap in laps:
        if before is not None and before.run == lap.run and before.lap_number == lap.lap_number - 1 \
                and before.fuel_level is not None and lap.fuel_level is not None \
                and before.fuel_level > lap.fuel_level:
            used[lap.id] = before.fuel_level - lap.fuel_level
        before = lap
    return used


def _mean(values: list) -> float | None:
    return sum(values) / len(values) if values else None


def figures(laps: list, sets: list) -> dict:
    """a session in figures: over the whole of it, and for each run on one set of tyres.

    laps are (lap, how it counts) pairs in order. the spread is the standard
    deviation of the laps that count; nothing here is a judgement of them.
    """
    used = _fuel_used([lap for lap, _ in laps])
    counted = [lap for lap, seen in laps if _counts(lap, seen)]
    times = [lap.duration_ms for lap in counted]
    fastest = _best(counted)
    best = None if fastest is None else fastest.duration_ms
    spread = statistics.pstdev(times) if len(times) > 1 else None
    stints, current = [], None
    for lap, seen in laps:
        on = tyre_rules.fitted(sets, lap.run, lap.lap_number)
        key = (lap.run, None if on is None else on.id)
        if current is None or current["key"] != key:
            current = {"key": key, "run": lap.run, "compound": None if on is None else on.compound,
                       "from_lap": lap.lap_number, "to_lap": lap.lap_number, "laps": []}
            stints.append(current)
        current["to_lap"] = lap.lap_number
        current["laps"].append({"number": lap.lap_number, "ms": lap.duration_ms,
                                "counts": _counts(lap, seen), "barred": lap.barred, "fuel": used.get(lap.id)})
    for stint in stints:
        del stint["key"]
        mine = [one["ms"] for one in stint["laps"] if one["counts"]]
        fuel = [one["fuel"] for one in stint["laps"] if one["counts"] and one["fuel"] is not None]
        stint.update(counted=len(mine),
                     best_ms=min((one["ms"] for one in stint["laps"]
                                  if one["counts"] and not one["barred"]), default=None),
                     average_ms=None if not mine else round(_mean(mine)),
                     fuel_per_lap=None if not fuel else round(_mean(fuel), 3))
    fuel = [used[lap.id] for lap in counted if lap.id in used]
    return {
        # every lap with a time, the ones that do not count too
        "drive_ms": sum(lap.duration_ms for lap, _ in laps if lap.duration_ms is not None),
        "counted": len(times),
        "average_ms": None if not times else round(_mean(times)),
        "spread_ms": None if spread is None else round(spread),
        # how many of the laps that count are within a hundredth of the best of them
        "within_1pct": sum(1 for ms in times if ms <= best * 1.01) if best else 0,
        "fuel_per_lap": None if not fuel else round(_mean(fuel), 3),
        "fuel_laps": len(fuel),
        "stints": stints,
    }


def history(store: Store) -> list[dict]:
    """every session with a lap in it, the newest first."""
    before_races = store.led_to(WARM_UP_OVER)
    found = (summary(store, stored, before_races) for stored in store.sessions())
    return [session for session in found if session["laps"]]


def session(store: Store, session_id: int) -> dict:
    """one session to look back at: its laps, their sectors, and laps to set them against."""
    stored = store.session(session_id)
    laps = _laps(store, session_id)
    traced = store.traced_laps(session_id)
    sets = store.tyre_sets(session_id)
    sectors = SessionTracker.view(store, session_id).sector_table()
    by_lap = {} if sectors is None else {(row["run"], row["number"]): row for row in sectors["laps"]}
    rows = []
    for lap, seen in laps:
        on = tyre_rules.fitted(sets, lap.run, lap.lap_number)
        timed = by_lap.get((lap.run, lap.lap_number))
        rows.append({
            "id": lap.id, "run": lap.run, "number": lap.lap_number,
            "duration_ms": lap.duration_ms, "kind": seen.kind, "excluded": lap.excluded,
            "counts": _counts(lap, seen), "off_road_ms": lap.off_road_ms, "barred": lap.barred,
            "traced": lap.id in traced,
            "fuel_level": lap.fuel_level,
            "position": lap.position, "cars": lap.cars,
            "compound": None if on is None else on.compound,
            "sectors_ms": None if timed is None else list(timed["ms"]),
            "sectors_clean": None if timed is None else list(timed["clean"]),
        })
    # every lap at this track from other sessions that could be set against one of these:
    # the laps in the same car first, each fastest first, then the other cars'
    others = []
    if stored.track_id is not None:
        cars = {}
        for lap, of_session, created, car_code in store.laps_at(stored.track_id, session_id):
            if of_session not in cars:
                cars[of_session] = store.session(of_session).config.car or None
            others.append({"id": lap.id, "session": of_session, "created_wall_ms": created,
                           "run": lap.run, "number": lap.lap_number, "duration_ms": lap.duration_ms,
                           "car": cars[of_session], "barred": lap.barred,
                           "same_car": stored.car_code is not None and car_code == stored.car_code})
        others.sort(key=lambda other: (not other["same_car"], other["duration_ms"], other["id"]))
    return {
        "session": summary(store, stored),
        "laps": rows,
        "sectors": None if sectors is None else {
            "game": sectors["game"], "count": len(sectors["best_ms"]),
            "best_ms": sectors["best_ms"],
            "theoretical_best_ms": sectors["theoretical_best_ms"]},
        # laps at this track from other sessions, this car's first
        "others": others,
        "figures": figures(laps, sets),
    }


def across(store: Store, since_wall_ms: int | None = None) -> dict:
    """what has been driven, over every session or those begun since a moment: the totals,
    and for each track and car the best lap and the figures of the laps that count.

    a lap brought in from a file is someone else's driving and is left out. a session
    whose track was never known is in the totals and in no row.
    """
    totals = {"sessions": 0, "laps": 0, "counted": 0, "drive_ms": 0, "no_track": 0}
    places = {}
    for stored in store.sessions():
        if stored.config.mode == IMPORTED:
            continue
        if since_wall_ms is not None and (stored.created_wall_ms or 0) < since_wall_ms:
            continue
        laps = _laps(store, stored.id)
        if not laps:
            continue
        counted = [lap for lap, seen in laps if _counts(lap, seen)]
        drive_ms = sum(lap.duration_ms for lap, _ in laps if lap.duration_ms is not None)
        totals["sessions"] += 1
        totals["laps"] += len(laps)
        totals["counted"] += len(counted)
        totals["drive_ms"] += drive_ms
        track = stored.track_id if stored.track_id is not None else stored.config.track or None
        if track is None:
            totals["no_track"] += 1
            continue
        key = (track, stored.car_code if stored.car_code is not None else stored.config.car or None)
        # sessions come newest first: a place takes its names and its date from the newest
        place = places.setdefault(key, {
            "track": stored.config.track or None, "car": stored.config.car or None,
            "last_wall_ms": stored.created_wall_ms, "sessions": 0, "laps": 0, "drive_ms": 0,
            "times": [], "fuel": [], "best": None})
        place["sessions"] += 1
        place["laps"] += len(laps)
        place["drive_ms"] += drive_ms
        place["times"] += [lap.duration_ms for lap in counted]
        used = _fuel_used([lap for lap, _ in laps])
        place["fuel"] += [used[lap.id] for lap in counted if lap.id in used]
        best = _best(counted)
        if best is not None and (place["best"] is None or best.duration_ms < place["best"][0].duration_ms):
            place["best"] = (best, stored)
    rows = []
    for place in places.values():
        times, fuel, best = place.pop("times"), place.pop("fuel"), place.pop("best")
        on = None if best is None else tyre_rules.fitted(
            store.tyre_sets(best[1].id), best[0].run, best[0].lap_number)
        rows.append({
            **place, "counted": len(times),
            "best_ms": None if best is None else best[0].duration_ms,
            "best_lap_id": None if best is None else best[0].id,
            "best_session": None if best is None else best[1].id,
            "best_wall_ms": None if best is None else best[1].created_wall_ms,
            "best_compound": None if on is None else on.compound,
            "average_ms": None if not times else round(_mean(times)),
            # over the laps that count, whatever fuel rate each session was driven under
            "fuel_per_lap": None if not fuel else round(_mean(fuel), 3),
            "fuel_laps": len(fuel),
        })
    return {"since_wall_ms": since_wall_ms, "totals": totals, "places": rows}


def race_estimate(store: Store, session_id: int, race_ms: int | None = None,
                  race_laps: int | None = None) -> dict:
    """the laps and fuel a race would come to, from what one session measured: the
    average of its laps that count and the fuel they used a lap."""
    found = session(store, session_id)["figures"]
    if found["average_ms"] is None:
        raise ValueError("this session has no lap that counts to take a lap time from")
    if found["fuel_per_lap"] is None:
        raise ValueError("this session has no lap whose fuel was measured")
    worked = race_fuel(found["average_ms"], found["fuel_per_lap"], race_ms, race_laps)
    under = worked.one_more_under_ms
    tank = store.session(session_id).fuel_capacity
    return {
        # refuelling stops at least, from a full tank; None where the tank's size was not kept
        "tank": tank or None,
        "stops": max(0, math.ceil(worked.fuel / tank) - 1) if tank else None,
        "session_id": session_id, "race_ms": race_ms, "race_laps": race_laps,
        "pace_ms": found["average_ms"], "counted": found["counted"],
        "per_lap": found["fuel_per_lap"], "fuel_laps": found["fuel_laps"],
        "laps": worked.laps, "fuel": round(worked.fuel, 2),
        "fuel_one_more": None if worked.fuel_one_more is None else round(worked.fuel_one_more, 2),
        # the slowest average, to the thousandth, that is still under it
        "one_more_at_ms": None if under is None else -(-under.numerator // under.denominator) - 1,
    }
