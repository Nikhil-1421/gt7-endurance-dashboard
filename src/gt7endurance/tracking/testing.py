"""car testing over what is stored: every practice stint as a run, and the cars ranked.

a practice session is one car at one track. each of its stints on a known compound,
driven under one set of conditions from start to finish, is a run: its laps that count,
its best and average lap and its fuel a lap are the stint's own; how long a set lasts is
what was left of the tyres where they were photographed, and otherwise the stint length
practice suggests for that compound. how the car felt and what was decided about it
(keep, test again, rule out) are the driver's marks on the session.

the ranking itself is tracking/cartest.py. this reads the store and words nothing: what
it returns is ready to be sent to the page, which says it.
"""

from dataclasses import dataclass
from fractions import Fraction

from gt7endurance import catalog
from gt7endurance.storage.store import PRACTICE, Store
from gt7endurance.tracking import cartest, practice
from gt7endurance.tracking.session import SessionTracker
from gt7endurance.tracking.settings import describe

VERDICTS = ("keep", "retest", "out")
NOTES_LIMIT = 2000


@dataclass(frozen=True)
class Entry:
    run: cartest.Run
    session_id: int
    stint: int
    from_lap: int
    laps: int
    conditions_text: str
    wear: dict | None


def marks_given(feel, verdict, notes) -> tuple[dict, str | None, str]:
    """the driver's marks on a car at a track, as they may be kept."""
    feel = cartest.feel_given(dict(feel or {}))
    if verdict is not None and verdict not in VERDICTS:
        raise ValueError(f"a verdict is one of: {', '.join(VERDICTS)}")
    notes = str(notes or "").strip()
    if len(notes) > NOTES_LIMIT:
        raise ValueError(f"notes are at most {NOTES_LIMIT} characters")
    return feel, verdict, notes


def _car(stored) -> str | None:
    return str(stored.car_code) if stored.car_code is not None else stored.config.car or None


def _track(stored) -> str | None:
    return str(stored.track_id) if stored.track_id is not None else stored.config.track or None


def entries(store: Store, since_wall_ms: int | None = None) -> list[Entry]:
    """every run there is to rank, the oldest first."""
    marks, found = store.car_marks(), []
    for stored in sorted(store.sessions(PRACTICE), key=lambda one: one.id):
        if since_wall_ms is not None and (stored.created_wall_ms or 0) < since_wall_ms:
            continue
        car, track = _car(stored), _track(stored)
        if car is None or track is None:
            continue
        said = practice.findings(SessionTracker.view(store, stored.id))
        suggested = {(c.compound, practice._key(c.conditions)): c.suggested[0]
                     for c in said.compounds if c.suggested}
        worn = {(kept.run, kept.from_lap): kept for kept in store.tyre_wear(stored.id)}
        mine = marks.get(stored.id)
        first = True
        for stint in said.stints:
            if stint.compound is None or stint.changed_on:
                continue
            key = practice._key(stint.conditions)
            kept = worn.get((stint.run, stint.from_lap))
            wear = cartest.wear(kept.left, kept.laps) if kept else None
            found.append(Entry(
                cartest.Run(
                    car=car, track=track, compound=stint.compound, conditions=key, clean=stint.counted,
                    best_ms=stint.best_ms, average_ms=stint.average_ms,
                    life=suggested.get((stint.compound, key)), fuel_per_lap=stint.fuel_per_lap,
                    wear_rate=wear.rate if wear and wear.rate > 0 else None,
                    # a session's marks count once, however many stints it had
                    feel=mine.feel if mine and first else {},
                    ruled_out=bool(mine and mine.verdict == "out")),
                stored.id, stint.run, stint.from_lap, stint.laps, describe(stint.conditions),
                None if kept is None else {"left": kept.left, "laps": kept.laps, "worst": wear.worst,
                                           "life": wear.life, "photo": kept.has_photo}))
            first = False
    return found


def _tenth(value) -> float | None:
    return None if value is None else round(float(value), 1)


def _run(entry: Entry) -> dict:
    run = entry.run
    return {"session_id": entry.session_id, "stint": entry.stint, "from_lap": entry.from_lap,
            "car": run.car, "track": run.track, "compound": run.compound, "laps": entry.laps,
            "clean": run.clean, "short": run.short, "best_ms": run.best_ms,
            "average_ms": _tenth(run.average_ms), "life": run.life,
            "fuel_per_lap": None if run.fuel_per_lap is None else round(run.fuel_per_lap, 3),
            "wear_rate": None if run.wear_rate is None else round(float(run.wear_rate), 2),
            "wear": entry.wear, "conditions": entry.conditions_text}


def report(store: Store, since_wall_ms: int | None = None, group: str | None = None,
           weights: dict | None = None) -> dict:
    """the cars tested, ranked, with everything the ranking rests on."""
    every = entries(store, since_wall_ms)
    cars_known = catalog.car_list()

    def group_of(car: str) -> str | None:
        known = cars_known.get(int(car)) if car.isdigit() else None
        return known.group_name if known else None

    groups = sorted({group_of(entry.run.car) for entry in every} - {None})
    if group is not None:
        every = [entry for entry in every if group_of(entry.run.car) == group]
    by_run = {id(entry.run): entry for entry in every}
    runs = [entry.run for entry in every]
    ranking = cartest.rank(runs, weights)
    sessions = {stored.id: stored for stored in store.sessions(PRACTICE)}
    marks = store.car_marks()
    names = {"cars": {}, "tracks": {}}
    for entry in every:
        stored = sessions[entry.session_id]
        names["cars"].setdefault(entry.run.car, {"name": stored.config.car or entry.run.car,
                                                 "group": group_of(entry.run.car)})
        names["tracks"].setdefault(entry.run.track, stored.config.track or entry.run.track)

    boards = {}
    for track in names["tracks"]:
        compounds = sorted({run.compound for run in runs if run.track == track and run.timed})
        boards[track] = {
            compound or "all": {
                by: [{**_run(by_run[id(row.run)]), "gap_ms": _tenth(row.gap_ms)}
                     for row in cartest.board(runs, track, compound, by=by)]
                for by in ("average", "best")}
            for compound in (None, *compounds)}
    best_at = cartest.by_track(runs, names["tracks"])
    listed = {}
    for entry in every:
        stored = sessions[entry.session_id]
        mine = marks.get(entry.session_id)
        listed.setdefault(entry.session_id, {
            "session_id": entry.session_id, "car": entry.run.car, "track": entry.run.track,
            "began_wall_ms": stored.created_wall_ms,
            "feel": mine.feel if mine else {}, "verdict": mine.verdict if mine else None,
            "notes": mine.notes if mine else "", "runs": []})["runs"].append(_run(entry))
    return {
        "groups": groups, "group": group, "weights": ranking.weights,
        "parts": list(cartest.PARTS), "feel": list(cartest.FEEL), "verdicts": list(VERDICTS),
        "full_run": cartest.FULL_RUN, "worn_out": cartest.WORN_OUT, **names,
        "scored": [{"car": one.car, "score": _tenth(one.score),
                    "parts": {part: _tenth(value) for part, value in one.parts.items()},
                    "tests": one.tests, "tracks": one.tracks, "ruled_out": one.ruled_out}
                   for one in ranking.scored],
        "waiting": [{"car": one.car, "why": one.why, "clean": one.clean} for one in ranking.waiting],
        "next": [{"what": one.what, "car": one.car, "track": one.track, "compound": one.compound}
                 for one in cartest.worth_testing(runs, ranking)],
        "boards": boards,
        "by_track": {car: {track: {"average_ms": _tenth(run.average_ms), "compound": run.compound}
                           for track, run in at.items()} for car, at in best_at.items()},
        "sessions": sorted(listed.values(), key=lambda one: -one["session_id"]),
    }
