"""looking back at what was recorded: the sessions there are, and one session's laps.

everything here is read from storage. nothing is worked out that the session
did not already hold, and nothing is changed.
"""

from gt7endurance.calc import pace as pace_calc
from types import SimpleNamespace

from gt7endurance.storage.store import IMPORTED, RACE, Store
from gt7endurance.tracking import tyres as tyre_rules
from gt7endurance.tracking.session import SessionTracker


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


def _is_warm_up(store: Store, stored) -> bool:
    taken = store.last_event(stored.id, "taken_as")
    return stored.config.mode == RACE and taken is not None \
        and taken.payload.get("what") == "warm_up"


def _imported(store: Store, stored) -> dict | None:
    if stored.config.mode != IMPORTED:
        return None
    said = store.last_event(stored.id, "lap_imported")
    payload = {} if said is None else said.payload
    return {"file": payload.get("file") or "", "from": payload.get("from") or ""}


def summary(store: Store, stored) -> dict:
    laps = _laps(store, stored.id)
    counted = [lap for lap, seen in laps if _counts(lap, seen)]
    best = min(counted, key=lambda lap: (lap.duration_ms, lap.id), default=None)
    placed = [lap for lap, _ in laps if lap.position]
    return {
        "id": stored.id, "created_wall_ms": stored.created_wall_ms,
        "mode": stored.config.mode, "warm_up": _is_warm_up(store, stored),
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


def history(store: Store) -> list[dict]:
    """every session with a lap in it, the newest first."""
    found = (summary(store, stored) for stored in store.sessions())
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
            "counts": _counts(lap, seen), "traced": lap.id in traced,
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
                           "car": cars[of_session],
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
    }
