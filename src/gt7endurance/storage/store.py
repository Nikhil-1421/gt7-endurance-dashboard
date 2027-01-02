"""sqlite storage for sessions, laps, pit stops, tyre sets and the audit log.

every change is one transaction. lap records are never deleted: a correction
keeps the original value, and every correction, exclusion and recovery is
written to the append-only events table.
"""

import json
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path

from gt7endurance.tracking.clock import ClockState, wall_clock_ms
from gt7endurance.tracking.laps import LapEvent, TrackerState
from gt7endurance.tracking.trace import FIRST as TRACE_FIRST, LapTrace

SCHEMA_VERSION = 20
MAX_DURATION_MS = 24 * 60 * 60 * 1000
MAX_RACE_LAPS = 2000
# what a session is for. a race has a flag to reach; practice and qualifying are made of
# runs with no race clock, and a qualifying session may have a time limit of its own
RACE, PRACTICE, QUALIFYING = "race", "practice", "qualifying"
MODES = (RACE, PRACTICE, QUALIFYING)
# not a session that was driven here: a lap brought in from a file, kept in one of its own
IMPORTED = "imported"

_SCHEMA = """
create table sessions (
    id integer primary key,
    created_wall_ms integer not null,
    track text not null,
    car text not null,
    duration_ms integer not null,
    expected_lap_ms integer,
    rolling_window integer not null,
    started_wall_ms integer,
    adjust_ms integer not null default 0,
    ended_elapsed_ms integer,
    tracker_state text not null,
    last_alive_wall_ms integer,
    car_code integer,
    track_id integer,
    planned_pit_losses text not null default '[]',
    clock_mode text,
    tyre_life text not null default '{}',
    race_settings text not null default '{}',
    racing_line text
);
create table laps (
    id integer primary key,
    session_id integer not null references sessions(id),
    run integer not null,
    lap_number integer not null,
    duration_ms integer,
    original_duration_ms integer,
    source text not null,
    kind text not null,
    corrected integer not null default 0,
    excluded integer not null default 0,
    boundary_observed integer not null,
    boundary_gap_packets integer not null,
    completed_elapsed_ms integer,
    recorded_wall_ms integer not null,
    packet_id integer,
    fuel_level real,
    ticks integer,
    tyre_temps text,
    sectors text,
    unique (session_id, run, lap_number)
);
create table pit_stops (
    id integer primary key,
    session_id integer not null references sessions(id),
    duration_ms integer not null,
    original_duration_ms integer not null,
    started_elapsed_ms integer,
    lap_number integer,
    source text not null,
    corrected integer not null default 0,
    recorded_wall_ms integer not null,
    run integer,
    detail text
);
create table tyre_sets (
    id integer primary key,
    session_id integer not null references sessions(id),
    run integer not null,
    from_lap integer not null,
    compound text not null,
    set_elapsed_ms integer,
    recorded_wall_ms integer not null,
    unique (session_id, run, from_lap)
);
create table events (
    id integer primary key,
    session_id integer not null references sessions(id),
    wall_ms integer not null,
    elapsed_ms integer,
    type text not null,
    payload text not null
);
"""


# one lap's trace, as tracking/trace.py packs it. kept apart from the laps so that reading
# the laps, which happens every second, never touches it
_TRACES = """
    create table lap_traces (
        lap_id integer primary key references laps(id),
        samples integer not null,
        missed integer not null,
        data blob not null
    );
"""

# a race of a set number of laps. a session with no time limit keeps 0 in duration_ms, a
# column older databases hold as not null
_RACE_LAPS = """
    alter table sessions add column race_laps integer;
"""

# what the session is for, and the fuel a lap is expected to use until laps have measured it
_MODE = """
    alter table sessions add column mode text not null default 'race';
    alter table sessions add column expected_fuel_per_lap real;
"""

# what a run was driven under, from a lap on: the car's settings (kind 'car') and the
# lobby's wear and fuel rates (kind 'lobby'). stints under different conditions are not
# averaged together
_CONDITIONS = """
    create table conditions (
        id integer primary key,
        session_id integer not null references sessions(id),
        run integer not null,
        from_lap integer not null,
        kind text not null,
        settings text not null,
        set_elapsed_ms integer,
        recorded_wall_ms integer not null,
        unique (session_id, run, from_lap, kind)
    );
"""

# the place in the race, and the cars in it, as each lap ended
_POSITION = """
    alter table laps add column position integer;
    alter table laps add column cars integer;
"""

# a set of tyres nobody entered: why the tracker took it to be the compound it holds
_ASSUMED = """
    alter table tyre_sets add column assumed text;
"""

# how long the car had all four wheels off the road on a lap, null where that is not known,
# and whether the driver has said the lap may be the fastest all the same
_OFF_ROAD = """
    alter table laps add column off_road_ms integer;
    alter table laps add column off_road_allowed integer not null default 0;
"""

# how much the car's tank holds, as the game says; null until a packet has said it
_TANK = """
    alter table sessions add column fuel_capacity real;
"""

# a race's settings kept under a name, to be picked again: the game's settings, the laps a
# set lasts, the race's length, and the track and car where they were known. no session's
_SAVED = """
    create table if not exists saved_settings (
        id integer primary key,
        name text not null unique collate nocase,
        settings text not null,
        tyre_life text not null default '{}',
        duration_ms integer,
        race_laps integer,
        track_id integer,
        car_code integer,
        saved_wall_ms integer not null
    );
"""

# what was left of each tyre at the end of a stint, read off a photograph of the game's tyre
# bars or typed in, with the laps the set had done. the photograph kept is the part of it
# with the bars, so that the reading can be checked against it
_WEAR = """
    create table if not exists tyre_wear (
        id integer primary key,
        session_id integer not null references sessions(id),
        run integer not null,
        from_lap integer not null,
        fl real not null,
        fr real not null,
        rl real not null,
        rr real not null,
        laps integer not null,
        photo blob,
        marks text not null default '[]',
        read_wall_ms integer not null,
        unique (session_id, run, from_lap)
    );
"""

# the driver's marks on a car at a track, which is a practice session: how it felt, what was
# decided about it, and notes
_MARKS = """
    create table if not exists car_marks (
        session_id integer primary key references sessions(id),
        feel text not null default '{}',
        verdict text,
        notes text not null default '',
        marked_wall_ms integer not null
    );
"""

_MIGRATIONS = {
    1: """
        alter table sessions add column car_code integer;
        alter table sessions add column track_id integer;
        alter table sessions add column planned_pit_losses text not null default '[]';
    """,
    2: """
        alter table sessions add column clock_mode text;
        alter table laps add column ticks integer;
    """,
    3: """
        alter table laps add column tyre_temps text;
    """,
    4: """
        create table tyre_sets (
            id integer primary key,
            session_id integer not null references sessions(id),
            run integer not null,
            from_lap integer not null,
            compound text not null,
            set_elapsed_ms integer,
            recorded_wall_ms integer not null,
            unique (session_id, run, from_lap)
        );
    """,
    5: """
        alter table sessions add column tyre_life text not null default '{}';
    """,
    6: """
        alter table pit_stops add column run integer;
        alter table pit_stops add column detail text;
    """,
    7: """
        alter table sessions add column race_settings text not null default '{}';
    """,
    8: """
        alter table laps add column sectors text;
        alter table sessions add column racing_line text;
    """,
    9: _TRACES,
    10: _RACE_LAPS,
    11: _MODE,
    12: _CONDITIONS,
    13: _POSITION,
    14: _ASSUMED,
    15: _OFF_ROAD,
    16: _TANK,
    17: _SAVED,
    18: _WEAR,
    19: _MARKS,
}


@dataclass(frozen=True)
class SessionConfig:
    """track and car are normally left empty and filled in from telemetry.

    a race is timed (duration_ms), or a set number of laps (race_laps), which
    the game reports and the tracker fills in. a session may be given neither:
    it is recorded all the same, and a lap race gets its length from the game.
    """

    duration_ms: int | None = None
    track: str = ""
    car: str = ""
    expected_lap_ms: int | None = None
    rolling_window: int = 5
    planned_pit_losses_ms: tuple[int, ...] = ()
    race_laps: int | None = None
    mode: str = RACE
    # litres a lap, taken from practice; stands in until this session has measured its own
    expected_fuel_per_lap: float | None = None

    def __post_init__(self):
        if self.mode not in (*MODES, IMPORTED):
            raise ValueError(f"a session is one of {', '.join(MODES)}")
        if self.mode != RACE and self.race_laps is not None:
            raise ValueError("only a race has a number of laps")
        if self.mode == PRACTICE and self.duration_ms is not None:
            raise ValueError("a practice session has no time limit")
        if self.expected_fuel_per_lap is not None and self.expected_fuel_per_lap <= 0:
            raise ValueError("expected fuel per lap must be positive")
        if any(loss <= 0 for loss in self.planned_pit_losses_ms):
            raise ValueError("planned pit losses must be positive")
        if self.duration_ms is not None and not 0 < self.duration_ms <= MAX_DURATION_MS:
            raise ValueError("duration must be between 1 ms and 24 hours")
        if self.race_laps is not None and not 0 < self.race_laps <= MAX_RACE_LAPS:
            raise ValueError(f"a race is from 1 to {MAX_RACE_LAPS} laps")
        if self.expected_lap_ms is not None and self.expected_lap_ms <= 0:
            raise ValueError("expected lap time must be positive")
        if self.rolling_window < 1:
            raise ValueError("rolling window must be at least 1 lap")


@dataclass(frozen=True)
class StoredSession:
    id: int
    config: SessionConfig
    clock: ClockState
    tracker: TrackerState
    last_alive_wall_ms: int | None
    car_code: int | None
    track_id: int | None
    clock_mode: str | None
    # laps a set of each compound is meant to last, as entered by the driver
    tyre_life: dict
    # the game's race settings as entered by the driver; see tracking/settings.py
    race_settings: dict
    # the lap that sectors and distance from the line are measured against
    racing_line: dict | None = None
    created_wall_ms: int | None = None
    # litres the car's tank holds; 0 for a car that has none
    fuel_capacity: float | None = None


@dataclass(frozen=True)
class StoredLap:
    id: int
    run: int
    lap_number: int
    duration_ms: int | None
    original_duration_ms: int | None
    source: str
    kind: str
    corrected: bool
    excluded: bool
    boundary_observed: bool
    boundary_gap_packets: int
    completed_elapsed_ms: int | None
    recorded_wall_ms: int
    packet_id: int | None
    fuel_level: float | None
    ticks: int | None
    tyre_temps: dict | None
    # sector times and what happened in each sector; see tracking/line.py
    sectors: dict | None = None
    # the place in the race and the cars in it as the lap ended, where the game gave them
    position: int | None = None
    cars: int | None = None
    # how long all four wheels were off the road; None where the packets did not say
    off_road_ms: int | None = None
    off_road_allowed: bool = False

    @property
    def barred(self) -> bool:
        """left the road, so not to be the fastest lap or the lap to beat unasked."""
        return bool(self.off_road_ms) and not self.off_road_allowed


@dataclass(frozen=True)
class StoredPitStop:
    id: int
    duration_ms: int
    original_duration_ms: int
    started_elapsed_ms: int | None
    lap_number: int | None
    source: str
    corrected: bool
    recorded_wall_ms: int
    run: int | None = None
    # for a stop seen in telemetry: fuel added, whether tyres were changed, packet ids
    detail: dict | None = None


@dataclass(frozen=True)
class StoredTyreSet:
    id: int
    run: int
    from_lap: int
    compound: str
    set_elapsed_ms: int | None
    recorded_wall_ms: int
    # None for tyres the driver entered; otherwise why the tracker took them to be these
    assumed: str | None = None


@dataclass(frozen=True)
class StoredConditions:
    id: int
    run: int
    from_lap: int
    # 'car' or 'lobby'
    kind: str
    settings: dict


@dataclass(frozen=True)
class StoredWear:
    run: int
    from_lap: int
    # percent left at each corner: fl, fr, rl, rr
    left: dict
    laps: int
    has_photo: bool
    marks: list


@dataclass(frozen=True)
class StoredMarks:
    feel: dict
    verdict: str | None
    notes: str


@dataclass(frozen=True)
class StoredEvent:
    id: int
    wall_ms: int
    elapsed_ms: int | None
    type: str
    payload: dict


@dataclass(frozen=True)
class SavedSettings:
    name: str
    settings: dict
    tyre_life: dict
    duration_ms: int | None
    race_laps: int | None
    track_id: int | None
    car_code: int | None
    saved_wall_ms: int


class Store:
    def __init__(self, path: str | Path, wall_ms=wall_clock_ms):
        self._wall_ms = wall_ms
        self._db = sqlite3.connect(str(path))
        self._db.row_factory = sqlite3.Row
        self._db.execute("pragma journal_mode = wal")
        self._db.execute("pragma synchronous = full")
        self._db.execute("pragma foreign_keys = on")

        version = self._db.execute("pragma user_version").fetchone()[0]
        if version == 0:
            self._db.executescript(_SCHEMA + _TRACES + _RACE_LAPS + _MODE + _CONDITIONS
                                   + _POSITION + _ASSUMED + _OFF_ROAD + _TANK + _SAVED + _WEAR + _MARKS)
            version = SCHEMA_VERSION
        while version in _MIGRATIONS:
            self._db.executescript(_MIGRATIONS[version])
            version += 1
        if version != SCHEMA_VERSION:
            raise RuntimeError(f"unsupported database version {version}")
        self._db.execute(f"pragma user_version = {SCHEMA_VERSION}")
        self._db.commit()

    def close(self) -> None:
        self._db.close()

    # sessions

    def create_session(self, config: SessionConfig) -> int:
        with self._db:
            cursor = self._db.execute(
                "insert into sessions (created_wall_ms, track, car, duration_ms, expected_lap_ms,"
                " rolling_window, tracker_state, planned_pit_losses, race_laps, mode,"
                " expected_fuel_per_lap)"
                " values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (self._wall_ms(), config.track, config.car, config.duration_ms or 0,
                 config.expected_lap_ms, config.rolling_window, json.dumps(asdict(TrackerState())),
                 json.dumps(list(config.planned_pit_losses_ms)), config.race_laps, config.mode,
                 config.expected_fuel_per_lap),
            )
            self._event(cursor.lastrowid, None, "session_created", asdict(config))
            return cursor.lastrowid

    def session(self, session_id: int) -> StoredSession:
        row = self._db.execute("select * from sessions where id = ?", (session_id,)).fetchone()
        if row is None:
            raise KeyError(f"no session {session_id}")
        return self._session(row)

    def running_session(self) -> StoredSession | None:
        row = self._db.execute(
            "select * from sessions where started_wall_ms is not null and ended_elapsed_ms is null"
            " order by id desc limit 1"
        ).fetchone()
        return None if row is None else self._session(row)

    def sessions(self, mode: str | None = None) -> list[StoredSession]:
        """every session, the newest first; only those of one mode when given."""
        rows = self._db.execute("select * from sessions order by id desc").fetchall()
        return [self._session(row) for row in rows if mode is None or row["mode"] == mode]

    def discard(self, session_id: int) -> None:
        """take out a session with nothing driven in it, and what was said about it."""
        with self._db:
            if self._db.execute("select 1 from laps where session_id = ?", (session_id,)).fetchone():
                raise ValueError(f"session {session_id} has laps in it")
            for table in ("events", "tyre_sets", "conditions", "pit_stops"):
                self._db.execute(f"delete from {table} where session_id = ?", (session_id,))
            self._db.execute("delete from sessions where id = ?", (session_id,))

    def withdraw_start(self, session_id: int, payload: dict, elapsed_ms=None) -> None:
        """put a session whose clock had started back to waiting for the start.

        for a start that turned out not to be one: nothing was recorded after
        it, and the game is back on a grid.
        """
        with self._db:
            self._db.execute(
                "update sessions set started_wall_ms = null, adjust_ms = 0, ended_elapsed_ms = null,"
                " clock_mode = null where id = ?", (session_id,))
            self._save_tracker(session_id, TrackerState(lap_count=0))
            self._event(session_id, elapsed_ms, "start_withdrawn", payload)

    def set_expected(self, session_id: int, lap_ms: int | None, fuel_per_lap: float | None,
                     payload: dict, elapsed_ms=None) -> None:
        """the lap time and the fuel a lap is expected to take, until laps have measured them."""
        if lap_ms is not None and lap_ms <= 0:
            raise ValueError("expected lap time must be positive")
        if fuel_per_lap is not None and fuel_per_lap <= 0:
            raise ValueError("expected fuel per lap must be positive")
        with self._db:
            self._db.execute(
                "update sessions set expected_lap_ms = ?, expected_fuel_per_lap = ? where id = ?",
                (lap_ms, fuel_per_lap, session_id))
            self._event(session_id, elapsed_ms, "expected_set", {
                "lap_ms": lap_ms, "fuel_per_lap": fuel_per_lap, **payload})

    def save_clock(self, session_id: int, clock: ClockState, event: str, elapsed_ms, payload=None):
        with self._db:
            self._db.execute(
                "update sessions set started_wall_ms = ?, adjust_ms = ?, ended_elapsed_ms = ?"
                " where id = ?",
                (clock.started_wall_ms, clock.adjust_ms, clock.ended_elapsed_ms, session_id),
            )
            self._event(session_id, elapsed_ms, event, payload or {})

    def save_tracker(self, session_id: int, tracker: TrackerState) -> None:
        with self._db:
            self._save_tracker(session_id, tracker)

    def set_car(self, session_id: int, car_code: int, name: str | None, elapsed_ms=None) -> None:
        with self._db:
            self._db.execute(
                "update sessions set car_code = ?, car = ? where id = ?",
                (car_code, name or "", session_id),
            )
            self._event(session_id, elapsed_ms, "car_identified",
                        {"car_code": car_code, "name": name})

    def set_fuel_capacity(self, session_id: int, litres: float) -> None:
        with self._db:
            self._db.execute("update sessions set fuel_capacity = ? where id = ?",
                             (litres, session_id))

    def set_track(self, session_id: int, track_id: int, name: str | None, payload: dict,
                  elapsed_ms=None) -> None:
        with self._db:
            self._db.execute(
                "update sessions set track_id = ?, track = ? where id = ?",
                (track_id, name or "", session_id),
            )
            self._event(session_id, elapsed_ms, "track_identified",
                        {"track_id": track_id, "name": name, **payload})

    def roads(self, not_session: int) -> list[tuple[int, int, list, list]]:
        """the roads driven before under a name: for each track that a session with a
        racing line was at, the track, the newest such session, its line's points and
        their heights (none in a line kept before heights were)."""
        rows = self._db.execute(
            "select id, track_id, racing_line from sessions where track_id is not null"
            " and racing_line is not null and id != ? order by id desc", (not_session,)).fetchall()
        out, seen = [], set()
        for row in rows:
            if row["track_id"] not in seen:
                seen.add(row["track_id"])
                line = json.loads(row["racing_line"])
                out.append((row["track_id"], row["id"], line["points"], line.get("heights", [])))
        return out

    def unnamed_roads(self, not_session: int) -> list[tuple[int, list]]:
        """sessions with a racing line and no track: each session and its line's points."""
        rows = self._db.execute(
            "select id, racing_line from sessions where track_id is null"
            " and racing_line is not null and id != ? order by id", (not_session,)).fetchall()
        return [(row["id"], json.loads(row["racing_line"])["points"]) for row in rows]

    def drop_track(self, session_id: int, payload: dict, elapsed_ms=None) -> None:
        """the track this session was taken to be at turned out not to be it."""
        with self._db:
            self._db.execute("update sessions set track_id = null, track = '' where id = ?",
                             (session_id,))
            self._event(session_id, elapsed_ms, "track_dropped", payload)

    def set_race_laps(self, session_id: int, laps: int, payload: dict, elapsed_ms=None) -> None:
        """the race is this many laps long: read from the game, or entered."""
        if not 0 < laps <= MAX_RACE_LAPS:
            raise ValueError(f"a race is from 1 to {MAX_RACE_LAPS} laps")
        with self._db:
            self._db.execute("update sessions set race_laps = ? where id = ?", (laps, session_id))
            self._event(session_id, elapsed_ms, "race_length_set", {"laps": laps, **payload})

    def set_duration(self, session_id: int, duration_ms: int, payload: dict,
                     elapsed_ms=None) -> None:
        """the race is this long by the clock: entered once the session existed."""
        if not 0 < duration_ms <= MAX_DURATION_MS:
            raise ValueError("a race is up to 24 hours long")
        with self._db:
            self._db.execute("update sessions set duration_ms = ? where id = ?",
                             (duration_ms, session_id))
            self._event(session_id, elapsed_ms, "race_length_set",
                        {"duration_ms": duration_ms, **payload})

    def set_clock_mode(self, session_id: int, mode: str, payload: dict, elapsed_ms=None) -> None:
        with self._db:
            self._db.execute("update sessions set clock_mode = ? where id = ?", (mode, session_id))
            self._event(session_id, elapsed_ms, "clock_calibrated", {"mode": mode, **payload})

    def set_tyre_life(self, session_id: int, compound: str, laps: int | None,
                      elapsed_ms=None) -> None:
        """the laps a set of this compound is meant to last; None clears it."""
        if laps is not None and not 1 <= laps <= 999:
            raise ValueError("tyre life must be between 1 and 999 laps")
        life = dict(self.session(session_id).tyre_life)
        before = life.pop(compound, None)
        if laps is not None:
            life[compound] = laps
        with self._db:
            self._db.execute("update sessions set tyre_life = ? where id = ?",
                             (json.dumps(life), session_id))
            self._event(session_id, elapsed_ms, "tyre_life_set", {
                "compound": compound, "laps": laps, "before": before})

    def set_race_settings(self, session_id: int, settings: dict, elapsed_ms=None) -> None:
        """replace the race settings; the caller has validated them."""
        before = self.session(session_id).race_settings
        with self._db:
            self._db.execute("update sessions set race_settings = ? where id = ?",
                             (json.dumps(settings), session_id))
            self._event(session_id, elapsed_ms, "race_settings_set", {
                "settings": settings, "before": before})

    def set_conditions(self, session_id: int, run: int, from_lap: int, kind: str, settings: dict,
                       elapsed_ms=None) -> int:
        """what the car or the lobby is set to from a lap on, replacing an entry for that lap."""
        row = self._db.execute(
            "select id from conditions where session_id = ? and run = ? and from_lap = ?"
            " and kind = ?", (session_id, run, from_lap, kind)).fetchone()
        with self._db:
            if row is None:
                entry = self._db.execute(
                    "insert into conditions (session_id, run, from_lap, kind, settings,"
                    " set_elapsed_ms, recorded_wall_ms) values (?, ?, ?, ?, ?, ?, ?)",
                    (session_id, run, from_lap, kind, json.dumps(settings), elapsed_ms,
                     self._wall_ms())).lastrowid
            else:
                entry = row["id"]
                self._db.execute("update conditions set settings = ? where id = ?",
                                 (json.dumps(settings), entry))
            self._event(session_id, elapsed_ms, "conditions_set", {
                "run": run, "from_lap": from_lap, "kind": kind, "settings": settings})
        return entry

    def conditions(self, session_id: int) -> list[StoredConditions]:
        rows = self._db.execute(
            "select * from conditions where session_id = ? order by run, from_lap, id",
            (session_id,)).fetchall()
        return [StoredConditions(r["id"], r["run"], r["from_lap"], r["kind"],
                                 json.loads(r["settings"])) for r in rows]

    # tyre wear at the end of a stint

    def set_tyre_wear(self, session_id: int, run: int, from_lap: int, left: dict, laps: int,
                      wall_ms: int, photo: bytes | None = None, marks: list | None = None) -> None:
        """keep what was left of the tyres after a stint, in place of any reading kept for
        it before. the caller has validated it."""
        with self._db:
            self._db.execute(
                "insert into tyre_wear (session_id, run, from_lap, fl, fr, rl, rr, laps, photo,"
                " marks, read_wall_ms) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
                " on conflict (session_id, run, from_lap) do update set fl = excluded.fl,"
                " fr = excluded.fr, rl = excluded.rl, rr = excluded.rr, laps = excluded.laps,"
                " photo = excluded.photo, marks = excluded.marks,"
                " read_wall_ms = excluded.read_wall_ms",
                (session_id, run, from_lap, left["fl"], left["fr"], left["rl"], left["rr"], laps,
                 photo, json.dumps(marks or []), wall_ms))

    def tyre_wear(self, session_id: int) -> list[StoredWear]:
        rows = self._db.execute(
            "select run, from_lap, fl, fr, rl, rr, laps, photo is not null as has_photo, marks"
            " from tyre_wear where session_id = ? order by run, from_lap", (session_id,)).fetchall()
        return [StoredWear(r["run"], r["from_lap"], {k: r[k] for k in ("fl", "fr", "rl", "rr")},
                           r["laps"], bool(r["has_photo"]), json.loads(r["marks"])) for r in rows]

    def tyre_photo(self, session_id: int, run: int, from_lap: int) -> bytes | None:
        row = self._db.execute(
            "select photo from tyre_wear where session_id = ? and run = ? and from_lap = ?",
            (session_id, run, from_lap)).fetchone()
        return None if row is None else row["photo"]

    def drop_tyre_wear(self, session_id: int, run: int, from_lap: int) -> bool:
        with self._db:
            gone = self._db.execute(
                "delete from tyre_wear where session_id = ? and run = ? and from_lap = ?",
                (session_id, run, from_lap))
        return gone.rowcount > 0

    # the driver's marks on a car at a track

    def set_car_marks(self, session_id: int, feel: dict, verdict: str | None, notes: str,
                      wall_ms: int) -> None:
        """keep the marks on a session's car, in place of any before. the caller has
        validated them."""
        with self._db:
            self._db.execute(
                "insert into car_marks (session_id, feel, verdict, notes, marked_wall_ms)"
                " values (?, ?, ?, ?, ?) on conflict (session_id) do update set"
                " feel = excluded.feel, verdict = excluded.verdict, notes = excluded.notes,"
                " marked_wall_ms = excluded.marked_wall_ms",
                (session_id, json.dumps(feel), verdict, notes, wall_ms))

    def car_marks(self) -> dict[int, StoredMarks]:
        rows = self._db.execute("select * from car_marks").fetchall()
        return {r["session_id"]: StoredMarks(json.loads(r["feel"]), r["verdict"], r["notes"])
                for r in rows}

    def backup(self, path) -> None:
        """a copy of the whole database as it stands, safe to take while it is in use."""
        target = sqlite3.connect(str(path))
        with target:
            self._db.backup(target)
        target.close()

    def set_racing_line(self, session_id: int, line: dict, from_lap: int, elapsed_ms=None) -> None:
        with self._db:
            self._db.execute("update sessions set racing_line = ? where id = ?",
                             (json.dumps(line), session_id))
            self._event(session_id, elapsed_ms, "racing_line_set", {
                "from_lap": from_lap, "points": len(line["points"]),
                "sectors": len(line["gates"]) + 1})

    def set_lap_sectors(self, session_id: int, run: int, lap_number: int, sectors: dict) -> None:
        """sector times for a lap already recorded: the lap the racing line was made from."""
        with self._db:
            self._db.execute(
                "update laps set sectors = ? where session_id = ? and run = ? and lap_number = ?",
                (json.dumps(sectors), session_id, run, lap_number))

    def add_pit_stop_detail(self, pit_stop_id: int, extra: dict, elapsed_ms=None) -> None:
        """more that became known about a stop after it was recorded, such as when it rejoined."""
        row = self._db.execute("select * from pit_stops where id = ?", (pit_stop_id,)).fetchone()
        if row is None:
            raise KeyError(f"no pit stop {pit_stop_id}")
        detail = {**(json.loads(row["detail"]) if row["detail"] else {}), **extra}
        with self._db:
            self._db.execute("update pit_stops set detail = ? where id = ?",
                             (json.dumps(detail), pit_stop_id))
            self._event(row["session_id"], elapsed_ms, "pit_stop_detail_added", {
                "pit_stop_id": pit_stop_id, **extra})

    def touch(self, session_id: int) -> None:
        with self._db:
            self._db.execute(
                "update sessions set last_alive_wall_ms = ? where id = ?",
                (self._wall_ms(), session_id),
            )

    # laps

    def record_laps(self, session_id, laps: list[LapEvent], completed_elapsed_ms,
                    tracker: TrackerState, tyre_temps: dict | None = None,
                    sectors: dict | None = None, traces: dict | None = None,
                    place: tuple | None = None, off_road: dict | None = None) -> list[LapEvent]:
        """store newly detected laps and the tracker state that follows them, atomically.

        a lap that is already stored is not written again; it is returned so the
        caller can report it. tyre_temps maps a lap number to that lap's figures,
        and traces to its LapTrace.
        """
        tyre_temps = tyre_temps or {}
        sectors = sectors or {}
        traces = traces or {}
        off_road = off_road or {}
        rejected = []
        with self._db:
            for lap in laps:
                exists = self._db.execute(
                    "select 1 from laps where session_id = ? and run = ? and lap_number = ?",
                    (session_id, lap.run, lap.lap_number),
                ).fetchone()
                if exists:
                    rejected.append(lap)
                    self._event(session_id, completed_elapsed_ms, "duplicate_lap_rejected", {
                        "run": lap.run, "lap_number": lap.lap_number,
                        "duration_ms": lap.duration_ms, "packet_id": lap.packet_id,
                    })
                    continue
                elapsed = completed_elapsed_ms if lap.boundary_observed else None
                added = self._db.execute(
                    "insert into laps (session_id, run, lap_number, duration_ms,"
                    " original_duration_ms, source, kind, boundary_observed,"
                    " boundary_gap_packets, completed_elapsed_ms, recorded_wall_ms, packet_id,"
                    " fuel_level, ticks, tyre_temps, sectors, position, cars, off_road_ms)"
                    " values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (session_id, lap.run, lap.lap_number, lap.duration_ms, lap.duration_ms,
                     lap.source, lap.kind, lap.boundary_observed, lap.boundary_gap_packets,
                     elapsed, self._wall_ms(), lap.packet_id, lap.fuel_level, lap.ticks,
                     json.dumps(tyre_temps[lap.lap_number]) if lap.lap_number in tyre_temps
                     else None,
                     json.dumps(sectors[lap.lap_number]) if lap.lap_number in sectors else None,
                     # the place belongs to the lap that ended on this packet, not to laps
                     # that went by unseen before it
                     place[0] if place and lap is laps[-1] else None,
                     place[1] if place and lap is laps[-1] else None,
                     off_road.get(lap.lap_number)),
                )
                trace = traces.get(lap.lap_number)
                if trace is not None:
                    self._db.execute(
                        "insert into lap_traces (lap_id, samples, missed, data) values (?, ?, ?, ?)",
                        (added.lastrowid, len(trace), trace.missed, trace.encode()))
                self._event(session_id, completed_elapsed_ms, "lap_recorded", {
                    "run": lap.run, "lap_number": lap.lap_number,
                    "duration_ms": lap.duration_ms, "source": lap.source, "kind": lap.kind,
                    "boundary_observed": lap.boundary_observed, "packet_id": lap.packet_id,
                })
            self._save_tracker(session_id, tracker)
        return rejected

    def lap_trace(self, lap_id: int) -> LapTrace | None:
        row = self._db.execute("select data from lap_traces where lap_id = ?", (lap_id,)).fetchone()
        return None if row is None else LapTrace.decode(row["data"])

    def first_traces(self, from_session: int, before_session: int | None = None) -> dict[int, bytes]:
        """the traces of these sessions still in the first format, packed, by lap id: the laps
        that have no fuel, tyre temperatures or steering in them."""
        rows = self._db.execute(
            "select t.lap_id, t.data from lap_traces t join laps l on l.id = t.lap_id"
            " where substr(t.data, 5, 1) = x'01' and l.session_id >= ?"
            " and (? is null or l.session_id < ?)",
            (from_session, before_session, before_session)).fetchall()
        return {row["lap_id"]: bytes(row["data"]) for row in rows}

    def add_to_traces(self, traces: dict[int, bytes], source: str) -> int:
        """put back traces that have been given their later columns from a recording. each
        must be the stored lap with nothing else changed, and the session keeps a note of it."""
        done: dict[int, list[int]] = {}
        with self._db:
            for lap_id, packed in traces.items():
                row = self._db.execute(
                    "select t.data, l.session_id, l.lap_number from lap_traces t"
                    " join laps l on l.id = t.lap_id where t.lap_id = ?", (lap_id,)).fetchone()
                if row is None:
                    continue
                old, new = LapTrace.decode(row["data"]), LapTrace.decode(packed)
                if any(getattr(old, name) != getattr(new, name) for name in TRACE_FIRST):
                    raise ValueError(f"the trace given for lap {lap_id} is not the one stored")
                self._db.execute("update lap_traces set data = ? where lap_id = ?", (packed, lap_id))
                done.setdefault(row["session_id"], []).append(row["lap_number"])
            for session_id, laps in done.items():
                self._event(session_id, None, "traces_filled_in",
                            {"laps": len(laps), "from": source,
                             "added": "fuel, tyre temperatures and steering where the packets had it"})
        return sum(len(laps) for laps in done.values())

    def traced_laps(self, session_id: int) -> dict[int, tuple[int, int]]:
        """the laps of a session that have a trace: lap id to (packets kept, packets missed)."""
        rows = self._db.execute(
            "select t.lap_id, t.samples, t.missed from lap_traces t join laps l on l.id = t.lap_id"
            " where l.session_id = ?", (session_id,)).fetchall()
        return {r["lap_id"]: (r["samples"], r["missed"]) for r in rows}

    @staticmethod
    def _lap(r) -> StoredLap:
        return StoredLap(
            id=r["id"], run=r["run"], lap_number=r["lap_number"], duration_ms=r["duration_ms"],
            original_duration_ms=r["original_duration_ms"], source=r["source"], kind=r["kind"],
            corrected=bool(r["corrected"]), excluded=bool(r["excluded"]),
            boundary_observed=bool(r["boundary_observed"]),
            boundary_gap_packets=r["boundary_gap_packets"],
            completed_elapsed_ms=r["completed_elapsed_ms"],
            recorded_wall_ms=r["recorded_wall_ms"], packet_id=r["packet_id"],
            fuel_level=r["fuel_level"], ticks=r["ticks"],
            tyre_temps=json.loads(r["tyre_temps"]) if r["tyre_temps"] else None,
            sectors=json.loads(r["sectors"]) if r["sectors"] else None,
            position=r["position"], cars=r["cars"],
            off_road_ms=r["off_road_ms"], off_road_allowed=bool(r["off_road_allowed"]),
        )

    def laps(self, session_id: int) -> list[StoredLap]:
        rows = self._db.execute(
            "select * from laps where session_id = ? order by run, lap_number", (session_id,)
        ).fetchall()
        return [self._lap(r) for r in rows]

    def lap(self, lap_id: int) -> tuple[StoredLap, int] | None:
        """one lap by its id, and the session it is in."""
        row = self._db.execute("select * from laps where id = ?", (lap_id,)).fetchone()
        return None if row is None else (self._lap(row), row["session_id"])

    def laps_at(self, track_id: int, not_session: int) -> list[tuple[StoredLap, int, int, int | None]]:
        """every lap at this track from other sessions that could be a lap to compare with or
        to beat, in any car, fastest first: each with its session, when that was created and
        its car. only laps timed whole, counted, kept packet by packet, and not through the
        pits: a lap through the pits is no measure of a lap."""
        rows = self._db.execute(
            "select l.*, s.id as of_session, s.created_wall_ms as created, s.car_code as car"
            " from laps l join sessions s on s.id = l.session_id"
            " join lap_traces t on t.lap_id = l.id"
            " where s.track_id = ? and s.id != ? and l.kind = 'normal' and l.excluded = 0"
            " and l.duration_ms is not null and l.ticks is not null order by l.duration_ms, l.id",
            (track_id, not_session)).fetchall()
        found = []
        for r in rows:
            lap = self._lap(r)
            if "pit" in sum((lap.sectors or {}).get("flags") or [], []):
                continue
            found.append((lap, r["of_session"], r["created"], r["car"]))
        return found

    def import_lap(self, lap, name: str = "") -> tuple[int, int, bool]:
        """keep a lap read from a file (tracking/lapfile.py), in a session of its own that
        says where it came from. returns the session, the lap, and whether it was new: a
        lap whose trace is already here, brought in before or driven here, is not kept twice."""
        there = self._db.execute(
            "select t.lap_id, l.session_id from lap_traces t join laps l on l.id = t.lap_id"
            " where t.data = ?", (lap.packed,)).fetchone()
        if there is not None:
            return there["session_id"], there["lap_id"], False
        now = self._wall_ms()
        with self._db:
            session_id = self._db.execute(
                "insert into sessions (created_wall_ms, track, car, duration_ms, rolling_window,"
                " tracker_state, car_code, track_id, mode) values (?, ?, ?, 0, 5, ?, ?, ?, ?)",
                (now, lap.track, lap.car, json.dumps(asdict(TrackerState())), lap.car_code,
                 lap.track_id, IMPORTED)).lastrowid
            lap_id = self._db.execute(
                "insert into laps (session_id, run, lap_number, duration_ms, original_duration_ms,"
                " source, kind, boundary_observed, boundary_gap_packets, recorded_wall_ms, ticks)"
                " values (?, 1, ?, ?, ?, 'imported', 'normal', 1, 0, ?, ?)",
                (session_id, lap.number, lap.duration_ms, lap.duration_ms, now, lap.ticks)).lastrowid
            self._db.execute(
                "insert into lap_traces (lap_id, samples, missed, data) values (?, ?, ?, ?)",
                (lap_id, len(lap.trace), lap.trace.missed, lap.packed))
            if lap.compound:
                self._db.execute(
                    "insert into tyre_sets (session_id, run, from_lap, compound, recorded_wall_ms)"
                    " values (?, 1, ?, ?, ?)", (session_id, lap.number, lap.compound, now))
            self._event(session_id, None, "lap_imported", {
                "file": name, "from": lap.driver, "written_by": lap.written_by,
                "lap": lap.number, "duration_ms": lap.duration_ms,
                "recorded_wall_ms": lap.recorded_wall_ms})
        return session_id, lap_id, True

    def correct_lap(self, lap_id: int, duration_ms: int, reason: str) -> None:
        if duration_ms <= 0:
            raise ValueError("lap time must be positive")
        row = self._lap_row(lap_id)
        with self._db:
            self._db.execute(
                "update laps set duration_ms = ?, corrected = 1 where id = ?", (duration_ms, lap_id)
            )
            self._event(row["session_id"], None, "lap_corrected", {
                "lap_id": lap_id, "run": row["run"], "lap_number": row["lap_number"],
                "from_ms": row["duration_ms"], "to_ms": duration_ms, "reason": reason,
            })

    def set_lap_excluded(self, lap_id: int, excluded: bool, reason: str) -> None:
        row = self._lap_row(lap_id)
        with self._db:
            self._db.execute("update laps set excluded = ? where id = ?", (excluded, lap_id))
            self._event(row["session_id"], None, "lap_excluded" if excluded else "lap_included", {
                "lap_id": lap_id, "run": row["run"], "lap_number": row["lap_number"],
                "reason": reason,
            })

    def allow_off_road(self, lap_id: int, allowed: bool, reason: str) -> None:
        """whether a lap that left the road may be the fastest all the same."""
        row = self._lap_row(lap_id)
        with self._db:
            self._db.execute("update laps set off_road_allowed = ? where id = ?", (allowed, lap_id))
            self._event(row["session_id"], None, "off_road_allowed" if allowed
                        else "off_road_barred", {
                "lap_id": lap_id, "run": row["run"], "lap_number": row["lap_number"],
                "reason": reason})

    def laps_not_told(self, from_session: int, before_session: int | None = None) -> dict[int, int]:
        """the laps of these sessions that nothing says left the road or did not: the lap's
        id by the packet it ended on."""
        rows = self._db.execute(
            "select id, packet_id from laps where off_road_ms is null and packet_id is not null"
            " and boundary_observed = 1 and duration_ms is not null and session_id >= ?"
            " and (? is null or session_id < ?)",
            (from_session, before_session, before_session)).fetchall()
        return {row["packet_id"]: row["id"] for row in rows}

    def tell_off_road(self, laps: dict[int, int], source: str) -> int:
        """the time off the road for laps recorded before it was kept, read from a recording."""
        done: dict[int, list[int]] = {}
        with self._db:
            for lap_id, off_ms in laps.items():
                row = self._lap_row(lap_id)
                self._db.execute("update laps set off_road_ms = ? where id = ?"
                                 " and off_road_ms is null", (off_ms, lap_id))
                if off_ms:
                    done.setdefault(row["session_id"], []).append(row["lap_number"])
            for session_id, numbers in done.items():
                self._event(session_id, None, "off_road_found", {"laps": numbers, "from": source})
        return sum(len(numbers) for numbers in done.values())

    def set_lap_kind(self, lap_id: int, kind: str, reason: str) -> None:
        row = self._lap_row(lap_id)
        with self._db:
            self._db.execute("update laps set kind = ? where id = ?", (kind, lap_id))
            self._event(row["session_id"], None, "lap_kind_changed", {
                "lap_id": lap_id, "run": row["run"], "lap_number": row["lap_number"],
                "from": row["kind"], "to": kind, "reason": reason,
            })

    # pit stops

    def add_pit_stop(self, session_id, duration_ms, source, started_elapsed_ms=None,
                     lap_number=None, run=None, detail=None) -> int:
        """record a stop. lap_number is the first lap after it; duration is time at a standstill.

        a stop that was only partly seen has the standstill that was seen, which is none at
        all when the whole stop was missed.
        """
        unseen = duration_ms == 0 and bool((detail or {}).get("partly_seen"))
        if duration_ms <= 0 and not unseen:
            raise ValueError("pit stop duration must be positive")
        with self._db:
            cursor = self._db.execute(
                "insert into pit_stops (session_id, duration_ms, original_duration_ms,"
                " started_elapsed_ms, lap_number, source, recorded_wall_ms, run, detail)"
                " values (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (session_id, duration_ms, duration_ms, started_elapsed_ms, lap_number, source,
                 self._wall_ms(), run, None if detail is None else json.dumps(detail)),
            )
            self._event(session_id, started_elapsed_ms, "pit_stop_recorded", {
                "pit_stop_id": cursor.lastrowid, "duration_ms": duration_ms, "source": source,
                "lap_number": lap_number, "run": run, **(detail or {}),
            })
            return cursor.lastrowid

    def correct_pit_stop(self, pit_stop_id: int, duration_ms: int, reason: str) -> None:
        if duration_ms <= 0:
            raise ValueError("pit stop duration must be positive")
        row = self._db.execute("select * from pit_stops where id = ?", (pit_stop_id,)).fetchone()
        if row is None:
            raise KeyError(f"no pit stop {pit_stop_id}")
        with self._db:
            self._db.execute(
                "update pit_stops set duration_ms = ?, corrected = 1 where id = ?",
                (duration_ms, pit_stop_id),
            )
            self._event(row["session_id"], None, "pit_stop_corrected", {
                "pit_stop_id": pit_stop_id, "from_ms": row["duration_ms"], "to_ms": duration_ms,
                "reason": reason,
            })

    def pit_stops(self, session_id: int) -> list[StoredPitStop]:
        rows = self._db.execute(
            "select * from pit_stops where session_id = ? order by id", (session_id,)
        ).fetchall()
        return [
            StoredPitStop(
                id=r["id"], duration_ms=r["duration_ms"],
                original_duration_ms=r["original_duration_ms"],
                started_elapsed_ms=r["started_elapsed_ms"], lap_number=r["lap_number"],
                source=r["source"], corrected=bool(r["corrected"]),
                recorded_wall_ms=r["recorded_wall_ms"], run=r["run"],
                detail=None if r["detail"] is None else json.loads(r["detail"]),
            )
            for r in rows
        ]

    # tyre sets

    def set_tyres(self, session_id, run, from_lap, compound, elapsed_ms=None,
                  assumed: str | None = None) -> int:
        """record that a compound was fitted from a lap, replacing an entry for the same lap.

        assumed is why the tracker took the tyres to be these with nothing said. an
        entry by the driver has none, and one made over an assumption settles it.
        """
        if from_lap < 1:
            raise ValueError("tyres are fitted from lap 1 or later")
        if not compound:
            raise ValueError("compound is required")
        row = self._db.execute(
            "select * from tyre_sets where session_id = ? and run = ? and from_lap = ?",
            (session_id, run, from_lap),
        ).fetchone()
        with self._db:
            if row is None:
                tyre_set_id = self._db.execute(
                    "insert into tyre_sets (session_id, run, from_lap, compound, set_elapsed_ms,"
                    " recorded_wall_ms, assumed) values (?, ?, ?, ?, ?, ?, ?)",
                    (session_id, run, from_lap, compound, elapsed_ms, self._wall_ms(), assumed),
                ).lastrowid
            else:
                tyre_set_id = row["id"]
                self._db.execute("update tyre_sets set compound = ?, assumed = ? where id = ?",
                                 (compound, assumed, tyre_set_id))
            self._event(session_id, elapsed_ms, "tyres_set", {
                "tyre_set_id": tyre_set_id, "run": run, "from_lap": from_lap,
                "compound": compound, "replaced": None if row is None else row["compound"],
                "assumed": assumed,
                "was_assumed": None if row is None else row["assumed"],
            })
        return tyre_set_id

    def leave_tyres_assumed(self, tyre_set_id: int, why: str, elapsed_ms=None) -> None:
        """tyres taken to be a compound stay so, unconfirmed, and are asked about no more."""
        row = self._db.execute("select * from tyre_sets where id = ?", (tyre_set_id,)).fetchone()
        if row is None:
            raise ValueError(f"tyre set {tyre_set_id} does not exist")
        if row["assumed"] is None:
            raise ValueError("those tyres were entered, not assumed")
        with self._db:
            self._db.execute("update tyre_sets set assumed = ? where id = ?", (why, tyre_set_id))
            self._event(row["session_id"], elapsed_ms, "tyres_left_assumed", {
                "tyre_set_id": tyre_set_id, "run": row["run"], "from_lap": row["from_lap"],
                "compound": row["compound"], "was_assumed": row["assumed"]})

    def move_tyre_set(self, tyre_set_id: int, from_lap: int, elapsed_ms=None,
                      reason: str | None = None) -> None:
        if from_lap < 1:
            raise ValueError("tyres are fitted from lap 1 or later")
        row = self._db.execute("select * from tyre_sets where id = ?", (tyre_set_id,)).fetchone()
        if row is None:
            raise KeyError(f"no tyre set {tyre_set_id}")
        taken = self._db.execute(
            "select 1 from tyre_sets where session_id = ? and run = ? and from_lap = ? and id != ?",
            (row["session_id"], row["run"], from_lap, tyre_set_id),
        ).fetchone()
        if taken is not None:
            raise ValueError(f"another set of tyres is already entered from lap {from_lap}")
        with self._db:
            self._db.execute("update tyre_sets set from_lap = ? where id = ?",
                             (from_lap, tyre_set_id))
            self._event(row["session_id"], elapsed_ms, "tyre_set_moved", {
                "tyre_set_id": tyre_set_id, "run": row["run"], "compound": row["compound"],
                "from": row["from_lap"], "to": from_lap, "reason": reason,
            })

    def remove_tyre_set(self, tyre_set_id: int, elapsed_ms=None) -> None:
        row = self._db.execute("select * from tyre_sets where id = ?", (tyre_set_id,)).fetchone()
        if row is None:
            raise KeyError(f"no tyre set {tyre_set_id}")
        with self._db:
            self._db.execute("delete from tyre_sets where id = ?", (tyre_set_id,))
            self._event(row["session_id"], elapsed_ms, "tyre_set_removed", {
                "tyre_set_id": tyre_set_id, "run": row["run"], "from_lap": row["from_lap"],
                "compound": row["compound"],
            })

    def tyre_sets(self, session_id: int) -> list[StoredTyreSet]:
        rows = self._db.execute(
            "select * from tyre_sets where session_id = ? order by run, from_lap", (session_id,)
        ).fetchall()
        return [
            StoredTyreSet(r["id"], r["run"], r["from_lap"], r["compound"], r["set_elapsed_ms"],
                          r["recorded_wall_ms"], r["assumed"])
            for r in rows
        ]

    # audit log

    # race settings kept under a name

    def keep_settings(self, name: str, settings: dict, tyre_life: dict | None = None,
                      duration_ms: int | None = None, race_laps: int | None = None,
                      track_id: int | None = None, car_code: int | None = None) -> None:
        """keep settings under a name, in place of any kept under it before. the caller has
        validated them."""
        with self._db:
            self._db.execute(
                "insert into saved_settings (name, settings, tyre_life, duration_ms, race_laps,"
                " track_id, car_code, saved_wall_ms) values (?, ?, ?, ?, ?, ?, ?, ?)"
                " on conflict (name) do update set name = excluded.name,"
                " settings = excluded.settings, tyre_life = excluded.tyre_life,"
                " duration_ms = excluded.duration_ms, race_laps = excluded.race_laps,"
                " track_id = excluded.track_id, car_code = excluded.car_code,"
                " saved_wall_ms = excluded.saved_wall_ms",
                (name, json.dumps(settings), json.dumps(tyre_life or {}), duration_ms, race_laps,
                 track_id, car_code, self._wall_ms()))

    def kept_settings(self) -> list[SavedSettings]:
        """every set of settings kept, the newest first."""
        rows = self._db.execute(
            "select * from saved_settings order by saved_wall_ms desc, id desc").fetchall()
        return [SavedSettings(r["name"], json.loads(r["settings"]), json.loads(r["tyre_life"]),
                              r["duration_ms"], r["race_laps"], r["track_id"], r["car_code"],
                              r["saved_wall_ms"]) for r in rows]

    def drop_settings(self, name: str) -> bool:
        with self._db:
            return self._db.execute("delete from saved_settings where name = ?",
                                    (name,)).rowcount > 0

    def log_event(self, session_id: int, type: str, payload: dict, elapsed_ms=None) -> None:
        with self._db:
            self._event(session_id, elapsed_ms, type, payload)

    def last_event(self, session_id: int, type: str) -> StoredEvent | None:
        """the latest event of one type, or None."""
        row = self._db.execute(
            "select * from events where session_id = ? and type = ? order by id desc limit 1",
            (session_id, type)).fetchone()
        return None if row is None else StoredEvent(
            row["id"], row["wall_ms"], row["elapsed_ms"], row["type"], json.loads(row["payload"]))

    def led_to(self, why: str) -> set[int]:
        """the sessions that another took over from, for this reason."""
        rows = self._db.execute("select payload from events where type = 'follows'").fetchall()
        follows = [json.loads(row["payload"]) for row in rows]
        return {said["session"] for said in follows if said.get("why") == why}

    def events(self, session_id: int) -> list[StoredEvent]:
        rows = self._db.execute(
            "select * from events where session_id = ? order by id", (session_id,)
        ).fetchall()
        return [
            StoredEvent(r["id"], r["wall_ms"], r["elapsed_ms"], r["type"], json.loads(r["payload"]))
            for r in rows
        ]

    # internals

    def _event(self, session_id, elapsed_ms, type, payload) -> None:
        self._db.execute(
            "insert into events (session_id, wall_ms, elapsed_ms, type, payload)"
            " values (?, ?, ?, ?, ?)",
            (session_id, self._wall_ms(), elapsed_ms, type, json.dumps(payload)),
        )

    def _save_tracker(self, session_id, tracker: TrackerState) -> None:
        self._db.execute(
            "update sessions set tracker_state = ? where id = ?",
            (json.dumps(asdict(tracker)), session_id),
        )

    def _lap_row(self, lap_id: int):
        row = self._db.execute("select * from laps where id = ?", (lap_id,)).fetchone()
        if row is None:
            raise KeyError(f"no lap {lap_id}")
        return row

    def _session(self, row) -> StoredSession:
        return StoredSession(
            id=row["id"],
            config=SessionConfig(
                track=row["track"], car=row["car"], duration_ms=row["duration_ms"] or None,
                expected_lap_ms=row["expected_lap_ms"], rolling_window=row["rolling_window"],
                planned_pit_losses_ms=tuple(json.loads(row["planned_pit_losses"])),
                race_laps=row["race_laps"], mode=row["mode"],
                expected_fuel_per_lap=row["expected_fuel_per_lap"],
            ),
            clock=ClockState(
                duration_ms=row["duration_ms"] or None, started_wall_ms=row["started_wall_ms"],
                adjust_ms=row["adjust_ms"], ended_elapsed_ms=row["ended_elapsed_ms"],
            ),
            tracker=TrackerState(**json.loads(row["tracker_state"])),
            last_alive_wall_ms=row["last_alive_wall_ms"],
            car_code=row["car_code"],
            track_id=row["track_id"],
            clock_mode=row["clock_mode"],
            tyre_life=json.loads(row["tyre_life"]),
            race_settings=json.loads(row["race_settings"]),
            racing_line=json.loads(row["racing_line"]) if row["racing_line"] else None,
            created_wall_ms=row["created_wall_ms"], fuel_capacity=row["fuel_capacity"],
        )
