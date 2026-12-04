import sqlite3

import pytest

from builders import FakeTime, build_sample
from gt7endurance.storage.store import SessionConfig, Store
from gt7endurance.tracking.clock import ClockState
from gt7endurance.tracking.laps import LapTracker, TrackerState

EIGHT_HOURS_MS = 8 * 3_600_000
CONFIG = SessionConfig(track="Daytona Road Course", car="Porsche 911 RSR", duration_ms=EIGHT_HOURS_MS,
                       expected_lap_ms=106_000, rolling_window=5)


@pytest.fixture
def store(tmp_path):
    store = Store(tmp_path / "sessions.db", wall_ms=FakeTime().wall_ms)
    yield store
    store.close()


def lap_events(*steps, start_id=1000):
    tracker = LapTracker()
    events = []
    for offset, (lap_count, last_lap) in enumerate(steps):
        events += tracker.process(build_sample(start_id + offset, lap_count, last_lap))
    return events, tracker.state


def test_session_round_trip(store):
    session_id = store.create_session(CONFIG)
    session = store.session(session_id)
    assert session.config == CONFIG
    assert session.clock == ClockState(duration_ms=EIGHT_HOURS_MS)
    assert session.tracker == TrackerState()
    assert session.last_alive_wall_ms is None
    assert (session.car_code, session.track_id, session.clock_mode) == (None, None, None)
    assert [e.type for e in store.events(session_id)] == ["session_created"]


@pytest.mark.parametrize(
    "changes",
    [
        {"duration_ms": 0},
        {"duration_ms": -5},
        {"duration_ms": 24 * 3_600_000 + 1},
        {"expected_lap_ms": 0},
        {"rolling_window": 0},
        {"planned_pit_losses_ms": (60_000, 0)},
    ],
)
def test_invalid_configuration_is_rejected(changes):
    values = dict(duration_ms=EIGHT_HOURS_MS)
    values.update(changes)
    with pytest.raises(ValueError):
        SessionConfig(**values)


def test_unknown_ids_raise(store):
    with pytest.raises(KeyError):
        store.session(99)
    with pytest.raises(KeyError):
        store.correct_lap(99, 90_000, "typo")
    with pytest.raises(KeyError):
        store.correct_pit_stop(99, 60_000, "typo")


def test_running_session_is_the_started_unended_one(store):
    first = store.create_session(CONFIG)
    assert store.running_session() is None

    started = ClockState(EIGHT_HOURS_MS, started_wall_ms=1_800_000_000_000)
    store.save_clock(first, started, "session_started", 0)
    assert store.running_session().id == first

    ended = ClockState(EIGHT_HOURS_MS, started_wall_ms=1_800_000_000_000, ended_elapsed_ms=5_000)
    store.save_clock(first, ended, "session_ended", 5_000)
    assert store.running_session() is None
    assert store.session(first).clock == ended


def test_laps_are_stored_with_their_tracker_state(store):
    session_id = store.create_session(CONFIG)
    events, state = lap_events((1, None), (2, 83_900), (3, 91_000))

    rejected = store.record_laps(session_id, events, 181_498, state)

    assert rejected == []
    laps = store.laps(session_id)
    assert [(l.run, l.lap_number, l.duration_ms, l.kind, l.source) for l in laps] == [
        (1, 1, 83_900, "start", "telemetry"), (1, 2, 91_000, "normal", "telemetry"),
    ]
    assert all(l.original_duration_ms == l.duration_ms for l in laps)
    assert all(not l.corrected and not l.excluded and l.boundary_observed for l in laps)
    assert laps[1].completed_elapsed_ms == 181_498
    assert laps[1].packet_id == 1002
    assert store.session(session_id).tracker == state == TrackerState(run=1, lap_count=3)


def test_storing_the_same_lap_twice_is_refused_and_logged(store):
    session_id = store.create_session(CONFIG)
    events, state = lap_events((2, 90_000), (3, 91_000))
    store.record_laps(session_id, events, 100_000, state)

    again, _ = lap_events((2, 90_000), (3, 95_555), (4, 92_000))
    rejected = store.record_laps(session_id, again, 200_000, state)

    assert [(r.run, r.lap_number) for r in rejected] == [(1, 2)]
    laps = store.laps(session_id)
    assert [(l.lap_number, l.duration_ms) for l in laps] == [(2, 91_000), (3, 92_000)]
    assert [e.type for e in store.events(session_id)].count("duplicate_lap_rejected") == 1


def test_database_itself_refuses_a_duplicate_lap(store, tmp_path):
    session_id = store.create_session(CONFIG)
    events, state = lap_events((2, 90_000), (3, 91_000))
    store.record_laps(session_id, events, 100_000, state)

    raw = sqlite3.connect(tmp_path / "sessions.db")
    with pytest.raises(sqlite3.IntegrityError):
        raw.execute(
            "insert into laps (session_id, run, lap_number, source, kind, boundary_observed,"
            " boundary_gap_packets, recorded_wall_ms) values (?, 1, 2, 'telemetry', 'normal', 1, 0, 0)",
            (session_id,),
        )
    raw.close()


def test_lap_without_an_observed_boundary_has_no_completion_time(store):
    session_id = store.create_session(CONFIG)
    restored = LapTracker(TrackerState(run=1, lap_count=6))
    events = restored.process(build_sample(90_000, 9, last_lap=92_000))
    store.record_laps(session_id, events, 500_000, restored.state)

    laps = store.laps(session_id)
    assert [(l.lap_number, l.duration_ms, l.source) for l in laps] == [
        (6, None, "missing"), (7, None, "missing"), (8, 92_000, "telemetry"),
    ]
    assert all(l.completed_elapsed_ms is None and not l.boundary_observed for l in laps)


def test_correction_keeps_the_original_and_is_audited(store):
    session_id = store.create_session(CONFIG)
    events, state = lap_events((2, 90_000), (3, 91_000))
    store.record_laps(session_id, events, 100_000, state)
    lap = store.laps(session_id)[0]

    store.correct_lap(lap.id, 91_250, "game showed 1:31.250")
    store.correct_lap(lap.id, 91_300, "misread")

    corrected = store.laps(session_id)[0]
    assert (corrected.duration_ms, corrected.original_duration_ms, corrected.corrected) == (
        91_300, 91_000, True)
    audit = [e.payload for e in store.events(session_id) if e.type == "lap_corrected"]
    assert [(a["from_ms"], a["to_ms"], a["reason"]) for a in audit] == [
        (91_000, 91_250, "game showed 1:31.250"), (91_250, 91_300, "misread"),
    ]
    with pytest.raises(ValueError):
        store.correct_lap(lap.id, 0, "nope")


def test_missing_lap_time_can_be_entered_by_hand(store):
    session_id = store.create_session(CONFIG)
    events, state = lap_events((2, 90_000), (3, None))
    store.record_laps(session_id, events, 100_000, state)
    lap = store.laps(session_id)[0]
    assert (lap.duration_ms, lap.source) == (None, "missing")

    store.correct_lap(lap.id, 92_100, "from the replay")

    entered = store.laps(session_id)[0]
    assert (entered.duration_ms, entered.original_duration_ms, entered.source, entered.corrected) == (
        92_100, None, "missing", True)


def test_exclusion_and_kind_changes_keep_the_record_and_are_audited(store):
    session_id = store.create_session(CONFIG)
    events, state = lap_events((2, 90_000), (3, 131_000))
    store.record_laps(session_id, events, 100_000, state)
    lap = store.laps(session_id)[0]

    store.set_lap_excluded(lap.id, True, "spin")
    store.set_lap_kind(lap.id, "pit", "stopped for fuel")
    changed = store.laps(session_id)[0]
    assert (changed.excluded, changed.kind, changed.duration_ms) == (True, "pit", 131_000)

    store.set_lap_excluded(lap.id, False, "counts after all")
    assert store.laps(session_id)[0].excluded is False
    types = [e.type for e in store.events(session_id)]
    assert types[-3:] == ["lap_excluded", "lap_kind_changed", "lap_included"]


def test_pit_stops_are_recorded_corrected_and_audited(store):
    session_id = store.create_session(CONFIG)
    first = store.add_pit_stop(session_id, 62_000, "manual", started_elapsed_ms=3_600_000, lap_number=34)
    store.add_pit_stop(session_id, 58_500, "manual")
    store.correct_pit_stop(first, 64_200, "timed from the replay")

    stops = store.pit_stops(session_id)
    assert [(s.duration_ms, s.original_duration_ms, s.corrected, s.source) for s in stops] == [
        (64_200, 62_000, True, "manual"), (58_500, 58_500, False, "manual"),
    ]
    assert (stops[0].started_elapsed_ms, stops[0].lap_number) == (3_600_000, 34)
    assert (stops[1].started_elapsed_ms, stops[1].lap_number) == (None, None)
    with pytest.raises(ValueError):
        store.add_pit_stop(session_id, 0, "manual")
    with pytest.raises(ValueError):
        store.correct_pit_stop(first, -1, "nope")


def test_events_are_kept_in_order_with_their_payload(store):
    session_id = store.create_session(CONFIG)
    store.log_event(session_id, "telemetry_gap", {"missed_packets": 300}, elapsed_ms=12_000)
    store.log_event(session_id, "note", {"text": "rain"})
    events = store.events(session_id)
    assert [e.type for e in events] == ["session_created", "telemetry_gap", "note"]
    assert (events[1].elapsed_ms, events[1].payload) == (12_000, {"missed_packets": 300})
    assert [e.id for e in events] == sorted(e.id for e in events)


def test_everything_survives_closing_and_reopening(tmp_path):
    path = tmp_path / "sessions.db"
    store = Store(path)
    session_id = store.create_session(CONFIG)
    events, state = lap_events((1, None), (2, 83_900), (3, 91_000))
    store.record_laps(session_id, events, 181_498, state)
    store.add_pit_stop(session_id, 62_000, "manual")
    store.touch(session_id)
    before = (store.session(session_id), store.laps(session_id), store.pit_stops(session_id),
              store.events(session_id))
    store.close()

    reopened = Store(path)
    after = (reopened.session(session_id), reopened.laps(session_id),
             reopened.pit_stops(session_id), reopened.events(session_id))
    reopened.close()

    assert after == before
    assert after[0].last_alive_wall_ms is not None


def test_sessions_do_not_share_laps(store):
    first, second = store.create_session(CONFIG), store.create_session(CONFIG)
    events, state = lap_events((2, 90_000), (3, 91_000))
    store.record_laps(first, events, 100_000, state)
    assert store.record_laps(second, events, 100_000, state) == []
    assert len(store.laps(first)) == len(store.laps(second)) == 1


def test_database_uses_write_ahead_logging_and_a_schema_version(tmp_path):
    path = tmp_path / "sessions.db"
    Store(path).close()
    raw = sqlite3.connect(path)
    assert raw.execute("pragma journal_mode").fetchone()[0] == "wal"
    assert raw.execute("pragma user_version").fetchone()[0] == 13
    raw.execute("pragma user_version = 99")
    raw.commit()
    raw.close()
    with pytest.raises(RuntimeError):
        Store(path)


def test_track_and_car_are_optional_and_filled_in_later(store):
    session_id = store.create_session(SessionConfig(duration_ms=EIGHT_HOURS_MS,
                                                    planned_pit_losses_ms=(61_000, 59_000)))
    session = store.session(session_id)
    assert (session.config.track, session.config.car) == ("", "")
    assert session.config.planned_pit_losses_ms == (61_000, 59_000)

    store.set_car(session_id, 3531, "AMG GT3 '20")
    store.set_track(session_id, 470, "Red Bull Ring", {"overlap": 0.9462})
    session = store.session(session_id)
    assert (session.car_code, session.config.car) == (3531, "AMG GT3 '20")
    assert (session.track_id, session.config.track) == (470, "Red Bull Ring")
    events = store.events(session_id)[-2:]
    assert [(e.type, e.payload) for e in events] == [
        ("car_identified", {"car_code": 3531, "name": "AMG GT3 '20"}),
        ("track_identified", {"track_id": 470, "name": "Red Bull Ring", "overlap": 0.9462}),
    ]


def test_version_1_database_is_upgraded_in_place(tmp_path):
    path = tmp_path / "sessions.db"
    raw = sqlite3.connect(path)
    raw.executescript("""
        create table sessions (
            id integer primary key, created_wall_ms integer not null, track text not null,
            car text not null, duration_ms integer not null, expected_lap_ms integer,
            rolling_window integer not null, started_wall_ms integer,
            adjust_ms integer not null default 0, ended_elapsed_ms integer,
            tracker_state text not null, last_alive_wall_ms integer);
        create table laps (
            id integer primary key, session_id integer not null references sessions(id),
            run integer not null, lap_number integer not null, duration_ms integer,
            original_duration_ms integer, source text not null, kind text not null,
            corrected integer not null default 0, excluded integer not null default 0,
            boundary_observed integer not null, boundary_gap_packets integer not null,
            completed_elapsed_ms integer, recorded_wall_ms integer not null, packet_id integer,
            fuel_level real, unique (session_id, run, lap_number));
        create table pit_stops (
            id integer primary key, session_id integer not null references sessions(id),
            duration_ms integer not null, original_duration_ms integer not null,
            started_elapsed_ms integer, lap_number integer, source text not null,
            corrected integer not null default 0, recorded_wall_ms integer not null);
        create table events (
            id integer primary key, session_id integer not null references sessions(id),
            wall_ms integer not null, elapsed_ms integer, type text not null, payload text not null);
        insert into sessions (created_wall_ms, track, car, duration_ms, rolling_window, tracker_state)
            values (1, 'Daytona Road Course', '911 RSR', 28800000, 5,
                    '{"run": 1, "lap_count": 12, "reset_from": null}');
        insert into laps (session_id, run, lap_number, duration_ms, original_duration_ms, source,
                          kind, boundary_observed, boundary_gap_packets, recorded_wall_ms)
            values (1, 1, 11, 106000, 106000, 'telemetry', 'normal', 1, 0, 2);
        pragma user_version = 1;
    """)
    raw.close()

    upgraded = Store(path)
    session = upgraded.session(1)
    assert (session.config.track, session.config.car) == ("Daytona Road Course", "911 RSR")
    assert (session.car_code, session.track_id) == (None, None)
    assert session.config.planned_pit_losses_ms == ()
    assert session.tracker == TrackerState(run=1, lap_count=12)
    assert [(l.duration_ms, l.ticks, l.tyre_temps) for l in upgraded.laps(1)] == [
        (106_000, None, None)]
    assert session.clock_mode is None
    assert upgraded.tyre_sets(1) == []
    assert session.tyre_life == {}
    assert session.race_settings == {}
    assert session.racing_line is None
    upgraded.set_tyres(1, 1, 1, "RM")
    upgraded.close()

    raw = sqlite3.connect(path)
    assert raw.execute("pragma user_version").fetchone()[0] == 13
    raw.close()


def test_tyre_temperatures_are_stored_with_their_lap(store):
    session_id = store.create_session(CONFIG)
    events, state = lap_events((1, None), (2, 83_900), (3, 91_000))
    figures = {"average": [57.4, 58.7, 59.8, 60.2], "low": [54.7, 54.4, 59.0, 58.8],
               "peak": [70.1, 81.9, 60.8, 61.8], "samples": 5029, "complete": True}
    store.record_laps(session_id, events, 181_498, state, {1: figures})

    first, second = store.laps(session_id)
    assert first.tyre_temps == figures
    assert second.tyre_temps is None


def test_tyre_sets_are_stored_replaced_removed_and_audited(store):
    session_id = store.create_session(CONFIG)
    first = store.set_tyres(session_id, 1, 1, "RM")
    second = store.set_tyres(session_id, 1, 30, "RS", elapsed_ms=3_180_000)
    assert store.set_tyres(session_id, 1, 30, "RH", elapsed_ms=3_200_000) == second

    assert [(s.id, s.run, s.from_lap, s.compound, s.set_elapsed_ms)
            for s in store.tyre_sets(session_id)] == [
        (first, 1, 1, "RM", None), (second, 1, 30, "RH", 3_180_000)]

    store.remove_tyre_set(first)
    assert [s.compound for s in store.tyre_sets(session_id)] == ["RH"]
    assert [(e.type, e.payload["compound"], e.payload.get("replaced"))
            for e in store.events(session_id) if e.type.startswith("tyre")] == [
        ("tyres_set", "RM", None), ("tyres_set", "RS", None), ("tyres_set", "RH", "RS"),
        ("tyre_set_removed", "RM", None)]

    with pytest.raises(ValueError):
        store.set_tyres(session_id, 1, 0, "RM")
    with pytest.raises(ValueError):
        store.set_tyres(session_id, 1, 2, "")
    with pytest.raises(KeyError):
        store.remove_tyre_set(first)


def test_tyre_sets_come_back_in_the_order_they_were_fitted(store):
    session_id = store.create_session(CONFIG)
    other = store.create_session(CONFIG)
    store.set_tyres(session_id, 2, 1, "RH")
    store.set_tyres(session_id, 1, 20, "RS")
    store.set_tyres(session_id, 1, 1, "RM")
    store.set_tyres(other, 1, 1, "IM")
    assert [(s.run, s.from_lap, s.compound) for s in store.tyre_sets(session_id)] == [
        (1, 1, "RM"), (1, 20, "RS"), (2, 1, "RH")]


def test_a_tyre_set_can_be_moved_to_another_lap_and_the_move_is_audited(store):
    session_id = store.create_session(CONFIG)
    first = store.set_tyres(session_id, 1, 1, "RM")
    second = store.set_tyres(session_id, 1, 31, "RS")
    store.move_tyre_set(second, 32, elapsed_ms=3_300_000)

    assert [(s.from_lap, s.compound) for s in store.tyre_sets(session_id)] == [
        (1, "RM"), (32, "RS")]
    moved = store.events(session_id)[-1]
    assert (moved.type, moved.payload["from"], moved.payload["to"], moved.elapsed_ms) == (
        "tyre_set_moved", 31, 32, 3_300_000)

    with pytest.raises(ValueError):
        store.move_tyre_set(second, 1)
    with pytest.raises(ValueError):
        store.move_tyre_set(second, 0)
    with pytest.raises(KeyError):
        store.move_tyre_set(999, 5)
    assert [s.from_lap for s in store.tyre_sets(session_id)] == [1, 32]
    assert first != second


def test_tyre_life_is_kept_per_compound_and_audited(store):
    session_id = store.create_session(CONFIG)
    assert store.session(session_id).tyre_life == {}
    store.set_tyre_life(session_id, "RM", 22)
    store.set_tyre_life(session_id, "RS", 12)
    store.set_tyre_life(session_id, "RM", 24, elapsed_ms=1_000)
    store.set_tyre_life(session_id, "RS", None)

    assert store.session(session_id).tyre_life == {"RM": 24}
    assert [(e.payload["compound"], e.payload["laps"], e.payload["before"])
            for e in store.events(session_id) if e.type == "tyre_life_set"] == [
        ("RM", 22, None), ("RS", 12, None), ("RM", 24, 22), ("RS", None, 12)]
    for laps in (0, -3, 1000):
        with pytest.raises(ValueError):
            store.set_tyre_life(session_id, "RM", laps)


def test_a_stop_seen_in_telemetry_keeps_what_was_seen(store):
    session_id = store.create_session(CONFIG)
    detail = {"fuel_added": 16.96, "tyres_changed": True, "lap_count": 4}
    store.add_pit_stop(session_id, 13_897, "telemetry", started_elapsed_ms=777_000, lap_number=4,
                       run=1, detail=detail)
    store.add_pit_stop(session_id, 60_000, "manual")

    seen, entered = store.pit_stops(session_id)
    assert (seen.run, seen.lap_number, seen.duration_ms, seen.detail) == (1, 4, 13_897, detail)
    assert (entered.run, entered.detail) == (None, None)
    recorded = [e for e in store.events(session_id) if e.type == "pit_stop_recorded"][0]
    assert (recorded.payload["fuel_added"], recorded.payload["run"]) == (16.96, 1)


def test_race_settings_are_kept_and_each_change_is_audited(store):
    session_id = store.create_session(CONFIG)
    assert store.session(session_id).race_settings == {}
    first = {"required_tyres": ["RH", "RM"], "refuel_lps": 3.0}
    store.set_race_settings(session_id, first)
    store.set_race_settings(session_id, {"required_tyres": ["RH"]}, elapsed_ms=5_000)

    assert store.session(session_id).race_settings == {"required_tyres": ["RH"]}
    changes = [e for e in store.events(session_id) if e.type == "race_settings_set"]
    assert [c.payload["before"] for c in changes] == [{}, first]
    assert changes[1].elapsed_ms == 5_000
