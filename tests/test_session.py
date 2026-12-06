from fractions import Fraction
from pathlib import Path

import math

import pytest

from builders import FakeTime, build_datagram, build_plain, build_sample
from gt7endurance.storage.store import SessionConfig, Store
from gt7endurance.telemetry.capture import CaptureReader
from gt7endurance.telemetry.packet import decode
from gt7endurance.telemetry.pipeline import TelemetryPipeline, TelemetrySample
from gt7endurance.calc.prediction import RaceState, predict
from gt7endurance.tracking.clock import ENDED, NOT_STARTED, RUNNING
from gt7endurance.tracking.session import SessionTracker

CAPTURE = Path(__file__).parent / "fixtures" / "captures" / "ps5-20261127-154926.gt7cap"
LE_MANS_STOP = Path(__file__).parent / "fixtures" / "captures" / "ps5-lemans-pitstop-20261127.gt7cap"
TEN_MINUTES = SessionConfig(duration_ms=600_000)
TICK_NS = 1_001_000_000 // 60

# positions in the capture of the packets where the lap counter increases
START, LAP_1_DONE, LAP_2_DONE = 395, 5424, 10879


@pytest.fixture(scope="module")
def capture():
    return list(CaptureReader(CAPTURE))


def lap_rows(store, session_id):
    return [(l.run, l.lap_number, l.duration_ms, l.kind, l.source) for l in store.laps(session_id)]


def event_types(store, session_id):
    return [e.type for e in store.events(session_id)]


def new_session(tmp_path, time, config=TEN_MINUTES, name="sessions.db"):
    store = Store(tmp_path / name, wall_ms=time.wall_ms)
    return store, SessionTracker.create(store, config, time.mono_ns, time.wall_ms)


def replay(session, time, records, shift=0):
    pipeline = TelemetryPipeline(on_sample=session.on_sample)
    for received_ns, datagram in records:
        time.follow(received_ns + shift)
        pipeline.feed(datagram, received_ns + shift)
    return pipeline


def elapsed_between(capture, start, end):
    return (capture[end][0] - capture[start][0]) // 1_000_000


def feed(session, time, steps, start_id=1000, lap_ms=90_000):
    for offset, (lap_count, last_lap) in enumerate(steps):
        time.advance_ms(lap_ms)
        session.on_sample(build_sample(start_id + offset, lap_count, last_lap, received_ns=time.mono))


# the ps5 capture, start to finish

def test_armed_session_starts_itself_names_car_and_track_and_records_laps(tmp_path, capture):
    time = FakeTime(mono_ns=capture[0][0])
    store, session = new_session(tmp_path, time)
    messages, recorded = [], []
    session.on_change = messages.append
    session.on_lap = recorded.append
    assert session.clock.status == NOT_STARTED

    replay(session, time, capture)

    assert session.clock.status == RUNNING
    assert session.clock.elapsed_ms() == elapsed_between(capture, START, -1)
    laps = store.laps(session.session_id)
    assert [(l.lap_number, l.duration_ms, l.kind, l.source) for l in laps] == [
        (1, 83_900, "start", "telemetry"), (2, 91_000, "normal", "telemetry"),
    ]
    assert [l.completed_elapsed_ms for l in laps] == [
        elapsed_between(capture, START, LAP_1_DONE), elapsed_between(capture, START, LAP_2_DONE),
    ]
    # the clock started on the packet that began lap 1, so lap 1 ends when its time has elapsed
    assert laps[0].completed_elapsed_ms == pytest.approx(83_900, abs=1)
    assert all(l.boundary_observed and l.run == 1 for l in laps)
    assert [e.lap_number for e in recorded] == [1, 2]

    stored = store.session(session.session_id)
    assert (stored.config.car, stored.car_code) == ("AMG GT3 '20", 3531)
    assert (stored.config.track, stored.track_id) == ("Red Bull Ring", 470)
    assert (session.car, session.track) == ("AMG GT3 '20", "Red Bull Ring")
    assert messages == [
        "car: AMG GT3 '20", "session clock started", "track: Red Bull Ring",
        "sectors: lap 2 is the racing line, the game's 3 sectors in 3 parts",
        "clock: this session's timing follows real time",
    ]
    assert [l.ticks for l in laps] == [5029, 5455]
    assert stored.clock_mode == "real"

    # lap 1 of a free run begins partway round, so the first whole lap, lap 2, is the line
    first, second = laps
    assert first.sectors is None
    assert sum(second.sectors["ms"]) == pytest.approx(5455 * 1001 / 60, abs=2)
    # the red bull ring's own sectors, mapped from a race a week after this recording
    assert session.racing_line.groups == (1, 1, 1)
    shown = session.sector_times()["laps"][0]
    assert sum(shown["ms"]) == 91_000 and shown["number"] == 2
    assert shown["ms"] == [23_190, 39_818, 27_992]
    assert second.sectors["flags"] == [[], [], []]
    assert len(stored.racing_line["points"]) == -(-5455 // 6) and session.racing_line.sectors == 3

    events = store.events(session.session_id)
    assert [e.type for e in events] == [
        "session_created", "car_identified", "session_started", "track_identified",
        "lap_recorded", "racing_line_set", "lap_recorded", "clock_calibrated",
    ]
    assert events[-1].payload == {
        "mode": "real", "run": 1, "lap_number": 2, "duration_ms": 91_000, "ticks": 5455}
    assert events[2].payload == {
        "trigger": "lap_counter_0_to_1", "packet_id": 801_806, "transition_observed": True,
        # out of the pits and over the line at speed
        "start": "rolling"}
    # the session was given a length, so these laps are its race and not a warm-up
    assert not session.warm_up
    assert events[3].payload["name"] == "Red Bull Ring"
    assert events[3].elapsed_ms == elapsed_between(capture, START, LAP_1_DONE)


def test_tyre_temperatures_are_tracked_per_lap_from_the_capture(tmp_path, capture):
    time = FakeTime(mono_ns=capture[0][0])
    store, session = new_session(tmp_path, time)
    replay(session, time, capture)

    first, second = [lap.tyre_temps for lap in store.laps(session.session_id)]
    # front left, front right, rear left, rear right, in degrees c at the tyre surface
    near = lambda values: pytest.approx(values, abs=0.06)
    assert first["average"] == near([57.4, 58.7, 59.8, 60.2])
    assert first["peak"] == near([70.1, 81.9, 60.8, 61.8])
    assert first["low"] == near([54.7, 54.4, 59.0, 58.8])
    assert second["average"] == near([58.5, 58.0, 59.9, 59.6])
    assert second["peak"] == near([74.1, 75.5, 61.5, 61.3])
    # one reading per packet of the lap, and every packet of both laps was seen
    assert (first["samples"], second["samples"]) == (5029, 5455)
    assert first["complete"] and second["complete"]
    for lap in (first, second):
        assert all(lo <= avg <= hi for lo, avg, hi in zip(lap["low"], lap["average"], lap["peak"]))


def test_tyre_temperatures_of_a_partly_seen_lap_are_marked_incomplete(tmp_path, capture):
    time = FakeTime(mono_ns=capture[0][0])
    store, session = new_session(tmp_path, time)
    replay(session, time, capture[:8000])
    store.close()

    later = FakeTime(mono_ns=capture[8000][0], wall_ms=time.wall)
    store = Store(tmp_path / "sessions.db", wall_ms=later.wall_ms)
    resumed = SessionTracker.resume(store, session.session_id, later.mono_ns, later.wall_ms)
    replay(resumed, later, capture[8000:])

    first, second = [lap.tyre_temps for lap in store.laps(session.session_id)]
    assert first["complete"] is True
    assert (second["complete"], second["samples"]) == (False, LAP_2_DONE - 8000)


def test_laps_missed_while_away_get_no_tyre_temperatures(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    feed(session, time, [(0, None), (1, None), (2, 84_000)])
    feed(session, time, [(5, 92_000)], start_id=30_000)
    assert [lap.tyre_temps is None for lap in store.laps(session.session_id)] == [
        False, True, True, True]


def test_paused_packets_stay_out_of_a_laps_tyre_temperatures(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)

    def send(packet_id, lap_count, temp, flags=1, last_lap=-1):
        packet = decode(build_plain(packet_id=packet_id, lap_count=lap_count, flags=flags,
                                    last_lap_raw=last_lap, tyre_temps=(temp,) * 4))
        time.follow(packet_id * TICK_NS)
        session.on_sample(TelemetrySample(packet, packet_id * TICK_NS, 0, False))

    send(1000, 0, 60.0)
    send(1001, 1, 60.0)
    send(1002, 1, 80.0)
    for packet_id in range(1003, 1013):
        send(packet_id, 1, 20.0, flags=1 | 2)
    send(1013, 2, 70.0, last_lap=84_000)

    tyres = store.laps(session.session_id)[0].tyre_temps
    assert (tyres["samples"], tyres["average"][0], tyres["low"][0]) == (2, 70.0, 60.0)


def test_tyres_are_fitted_from_lap_1_before_the_start(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    feed(session, time, [(7, None), (7, None)])
    session.set_tyres("RM")
    with pytest.raises(ValueError):
        session.set_tyres("RS", 3)
    assert [(s.run, s.from_lap, s.compound, s.set_elapsed_ms)
            for s in store.tyre_sets(session.session_id)] == [(1, 1, "RM", None)]


def test_a_tyre_change_applies_from_the_lap_in_progress_unless_told(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    session.set_tyres("RM")
    feed(session, time, [(0, None), (1, None), (2, 84_000), (3, 83_000)])

    changed = session.set_tyres("RS")
    session.set_tyres("RH", 4)
    with pytest.raises(ValueError):
        session.set_tyres("RH", 5)
    with pytest.raises(ValueError):
        session.set_tyres("soft")

    sets = store.tyre_sets(session.session_id)
    assert [(s.from_lap, s.compound) for s in sets] == [(1, "RM"), (3, "RS"), (4, "RH")]
    assert sets[1].set_elapsed_ms == 180_000

    session.remove_tyres(changed)
    with pytest.raises(ValueError):
        session.remove_tyres(changed)
    assert [s.compound for s in store.tyre_sets(session.session_id)] == ["RM", "RH"]


def test_tyres_picked_in_the_pits_count_from_the_right_lap(tmp_path, capture):
    time = FakeTime(mono_ns=capture[0][0])
    store, session = new_session(tmp_path, time)

    # before the start, and early on lap 1 with nothing yet to measure against
    replay(session, time, capture[:START])
    assert (session.lap_fraction(), session.lap_for_new_tyres()) == (None, 1)
    session.set_tyres("RM")

    # near the end of lap 2: the finish line is still ahead, so new tyres start with lap 3
    replay(session, time, capture[START:LAP_2_DONE - 300])
    # lap 1 of the capture was not a full lap, which is why this is over 1
    assert 1.05 < session.lap_fraction() < 1.15
    assert session.lap_for_new_tyres() == 3
    soft = session.set_tyres("RS")

    # just after the line on lap 3: tyres picked now are on for this lap
    replay(session, time, capture[LAP_2_DONE - 300:])
    assert session.lap_fraction() == pytest.approx(352 / 4291, abs=0.002)
    assert session.lap_for_new_tyres() == 3
    assert session.set_tyres("RH") == soft

    assert [(s.from_lap, s.compound) for s in store.tyre_sets(session.session_id)] == [
        (1, "RM"), (3, "RH")]


def test_position_on_the_lap_is_unknown_after_a_restart_until_the_next_lap(tmp_path, capture):
    time = FakeTime(mono_ns=capture[0][0])
    store, session = new_session(tmp_path, time)
    replay(session, time, capture[:LAP_1_DONE + 2000])
    assert session.lap_fraction() is not None
    store.close()

    later = FakeTime(mono_ns=capture[LAP_1_DONE + 2000][0], wall_ms=time.wall_ms())
    reopened = Store(tmp_path / "sessions.db", wall_ms=later.wall_ms)
    resumed = SessionTracker.resume(reopened, session.session_id, later.mono_ns, later.wall_ms)
    replay(resumed, later, capture[LAP_1_DONE + 2000:LAP_2_DONE - 300])
    assert (resumed.lap_fraction(), resumed.lap_for_new_tyres()) == (None, 2)
    replay(resumed, later, capture[LAP_2_DONE - 300:])
    # the lap seen in part is no measure, so the listed track length is used
    assert resumed.lap_fraction() == pytest.approx(352 / 4318, abs=0.002)


def test_a_tyre_set_can_be_moved_one_lap_either_way(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    first = session.set_tyres("RM")
    feed(session, time, [(0, None), (1, None), (2, 84_000), (3, 83_000)])
    second = session.set_tyres("RS")

    session.move_tyres(second, 4)
    assert [s.from_lap for s in store.tyre_sets(session.session_id)] == [1, 4]
    session.move_tyres(second, 3)
    with pytest.raises(ValueError):
        session.move_tyres(second, 5)
    with pytest.raises(ValueError):
        session.move_tyres(second, 1)
    with pytest.raises(ValueError):
        session.move_tyres(999, 3)
    assert [(s.id, s.from_lap) for s in store.tyre_sets(session.session_id)] == [
        (first, 1), (second, 3)]


def test_picking_again_corrects_a_pick_that_is_waiting_for_the_next_lap(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    feed(session, time, [(0, None), (1, None), (2, 84_000), (3, 83_000)])
    waiting = session.set_tyres("RM", 4)

    # the position on the lap is unknown here, so a pick alone would count from lap 3
    assert session.lap_for_new_tyres() == 4
    assert session.set_tyres("RS") == waiting
    assert [(s.from_lap, s.compound) for s in store.tyre_sets(session.session_id)] == [(4, "RS")]

    # once that lap is under way a new pick is a new set
    feed(session, time, [(4, 82_000), (5, 82_500)], start_id=2000)
    assert session.lap_for_new_tyres() == 5
    session.set_tyres("RH")
    assert [(s.from_lap, s.compound) for s in store.tyre_sets(session.session_id)] == [
        (4, "RS"), (5, "RH")]


THREE_HOURS = SessionConfig(duration_ms=3 * 3_600_000)


def drive(session, time, laps, start_id=1000):
    """laps as (lap counter, last lap time); fuel falls 2 l with every lap completed."""
    for offset, (lap_count, last_lap) in enumerate(laps):
        time.advance_ms(80_000)
        session.on_sample(build_sample(start_id + offset, lap_count, last_lap,
                                       fuel=100.0 - 2 * max(lap_count - 1, 0),
                                       received_ns=time.mono))
    return start_id + len(laps) - 1


def test_the_projection_uses_recent_laps_on_the_compound_now_fitted(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    session.set_tyres("RM")
    drive(session, time, [(0, None), (1, None), (2, 90_000)] + [(n, 84_000) for n in range(3, 8)])
    session.set_tyres("RS", 7)
    last = drive(session, time, [(8, 100_000), (9, 80_000), (10, 80_000)], start_id=2000)

    outlook = session.outlook(last)
    # laps 6 and 7 are the tyre change. on softs that leaves laps 8 and 9
    assert (outlook.compound, outlook.pace_on_compound) == ("RS", True)
    assert (outlook.choice.pace_ms, outlook.choice.laps_used) == (80_000, 2)
    # the tile figures still cover every tyre: laps 3, 4, 5, 8 and 9
    assert outlook.pace.rolling_ms == Fraction(84_000 * 3 + 80_000 * 2, 5)
    assert outlook.prediction.pace_ms == 80_000

    # a compound with no counted lap yet falls back to recent laps on anything
    session.set_tyres("RH", 10)
    outlook = session.outlook(last)
    assert (outlook.compound, outlook.pace_on_compound) == ("RH", False)
    assert outlook.choice.pace_ms == outlook.pace.rolling_ms == Fraction(84_000 * 4 + 80_000, 5)


def test_without_tyres_entered_the_projection_is_as_before(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    last = drive(session, time, [(0, None), (1, None), (2, 90_000), (3, 84_000), (4, 83_000)])
    outlook = session.outlook(last)
    assert (outlook.compound, outlook.pace_on_compound) == (None, False)
    assert outlook.choice.pace_ms == Fraction(167_000, 2)


def test_stint_outlook_gives_fuel_range_tyre_life_and_the_next_stop(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    session.set_tyres("RM")
    last = drive(session, time, [(0, None), (1, None), (2, 90_000)]
                 + [(n, 84_000) for n in range(3, 11)])
    outlook = session.outlook(last)

    # nothing entered about tyre life: fuel alone decides
    stint = session.stint(outlook, 82.0, 100.0)
    assert stint.fuel_use.per_lap == pytest.approx(2.0) and stint.fuel_use.laps_used == 5
    # 41 laps in the tank, and all of lap 10 taken as still to drive
    assert stint.fuel.laps_in_tank == pytest.approx(41.0)
    assert stint.fuel.last_lap == 50
    laps_to_go = outlook.prediction.race_additional_laps
    assert stint.final_lap == 10 + laps_to_go - 1 > 50
    assert stint.fuel.needed_to_flag == pytest.approx(2.0 * laps_to_go)
    assert stint.fuel.stops == 1 + int((2.0 * laps_to_go - 82.0) // 100)
    assert (stint.tyre_life_laps, stint.tyres) == (None, None)
    assert (stint.next_stop.by_lap, stint.next_stop.reason) == (50, "fuel")
    assert stint.stops_needed == stint.fuel.stops

    # mediums are meant to last 22 laps: laps 1 to 22
    session.set_tyre_life("RM", 22)
    stint = session.stint(outlook, 82.0, 100.0)
    assert (stint.tyres.last_lap, stint.tyres.laps_after_this) == (22, 12)
    assert (stint.next_stop.by_lap, stint.next_stop.reason) == (22, "tyres")
    assert stint.tyres.stops == -(-(stint.final_lap - 22) // 22)
    assert stint.stops_needed == max(stint.fuel.stops, stint.tyres.stops)
    with pytest.raises(ValueError):
        session.set_tyre_life("soft", 10)


def test_earlier_sets_of_the_same_compound_are_reported(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    session.set_tyres("RM")
    last = drive(session, time, [(0, None), (1, None)] + [(n, 84_000) for n in range(2, 13)])
    session.set_tyres("RS", 5)
    session.set_tyres("RM", 9)
    stint = session.stint(session.outlook(last), 78.0, 100.0)
    # the first mediums did laps 1 to 4; the softs in between are not mediums
    assert stint.previous_sets == (4,)


def test_no_fuel_figures_before_the_start_or_without_a_reading(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    stint = session.stint(session.outlook(None), 99.0, 100.0)
    assert (stint.fuel, stint.next_stop, stint.stops_needed, stint.final_lap) == (
        None, None, None, None)
    last = drive(session, time, [(0, None), (1, None), (2, 90_000), (3, 84_000), (4, 84_000)])
    assert session.stint(session.outlook(last), None, None).fuel is None


@pytest.fixture(scope="module")
def le_mans_stop():
    return list(CaptureReader(LE_MANS_STOP))


def joined_before_the_stop(tmp_path, records):
    """a session whose clock was started by hand, as when joining a race on lap 3."""
    time = FakeTime(mono_ns=records[0][0])
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    session.start()
    return time, store, session


def test_a_pit_stop_seen_in_telemetry_is_recorded_once(tmp_path, le_mans_stop):
    time, store, session = joined_before_the_stop(tmp_path, le_mans_stop)
    notices = []
    session.on_change = notices.append
    replay(session, time, le_mans_stop)

    (stop,) = store.pit_stops(session.session_id)
    # the car was worked on with the lap counter at 4, a few metres into that lap
    assert (stop.source, stop.run, stop.lap_number) == ("telemetry", 1, 4)
    assert stop.duration_ms == round(833 * 1001 / 60) == 13_897
    assert (stop.detail["fuel_added"], stop.detail["tyres_changed"]) == (16.96, True)
    assert notices[-3:] == [
        "in the pit lane", "pit stop: 17.0 l of fuel and new tyres, 13.9 s in the box",
        "back on track: 47.2 s from leaving it to rejoining"]
    # the game took the car over 1,672 packets before the lap counter moved; with no racing
    # line to measure against, it counts as back on track once past 90 km/h
    assert (stop.detail["seen_by"], stop.detail["lane_ms"]) == ("taken over", 47_231)
    assert stop.detail["entered_packet_id"] == 232183 - 1672
    assert "lane_loss_ms" not in stop.detail
    # lap 3 was recorded on the way; both laps at the stop are kept out of pace
    assert [lap.lap_number for lap in store.laps(session.session_id)] == [3]
    assert session.outlook(None).pace.eligible_laps == 0


def test_tyres_seen_to_change_wait_for_a_compound_and_give_it_their_lap(tmp_path, le_mans_stop):
    time, store, session = joined_before_the_stop(tmp_path, le_mans_stop)
    replay(session, time, le_mans_stop[:2000])
    assert session.unassigned_tyre_change() is None
    replay(session, time, le_mans_stop[2000:])

    assert session.unassigned_tyre_change() == 4
    assert session.lap_for_new_tyres() == 4
    # nothing is known of what came off, so the tyres are taken to be nothing and asked about
    assert session.tyres_asked_about() == {"from_lap": 4, "tyre_set_id": None, "compound": None}
    with pytest.raises(ValueError, match="no tyres are waiting"):
        session.leave_tyres()
    session.set_tyres("RM")
    assert [(s.from_lap, s.compound) for s in store.tyre_sets(session.session_id)] == [(4, "RM")]
    assert session.unassigned_tyre_change() is None


def test_new_tyres_with_nothing_said_are_taken_to_be_what_came_off_and_asked_about(tmp_path, le_mans_stop):
    time, store, session = joined_before_the_stop(tmp_path, le_mans_stop)
    session.set_tyres("RS", 1)
    notices = []
    session.on_change = notices.append
    replay(session, time, le_mans_stop)

    # no rules were given, so nothing settles it: the same again, until the driver says
    assert [(s.from_lap, s.compound, s.assumed) for s in store.tyre_sets(session.session_id)] == [
        (1, "RS", None), (4, "RS", "same")]
    assert "new tyres taken to be Racing Soft again until you say" in notices
    asked = session.tyres_asked_about()
    assert (asked["from_lap"], asked["compound"]) == (4, "RS")
    # a pick now says what those tyres are: it is not another change a lap later
    assert session.lap_for_new_tyres() == 4
    session.set_tyres("RM")
    assert [(s.from_lap, s.compound, s.assumed) for s in store.tyre_sets(session.session_id)] == [
        (1, "RS", None), (4, "RM", None)]
    assert session.tyres_asked_about() is None
    said = [e.payload for e in store.events(session.session_id) if e.type == "tyres_set"][-1]
    assert (said["replaced"], said["was_assumed"], said["assumed"]) == ("RS", "same", None)


def test_tyres_taken_to_be_the_same_can_be_left_so_and_stay_unconfirmed(tmp_path, le_mans_stop):
    time, store, session = joined_before_the_stop(tmp_path, le_mans_stop)
    session.set_tyres("RS", 1)
    replay(session, time, le_mans_stop)

    session.leave_tyres()
    assert [(s.from_lap, s.compound, s.assumed) for s in store.tyre_sets(session.session_id)] == [
        (1, "RS", None), (4, "RS", "left")]
    assert session.tyres_asked_about() is None
    assert [e.payload["was_assumed"] for e in store.events(session.session_id)
            if e.type == "tyres_left_assumed"] == ["same"]
    # nothing is waiting any more
    with pytest.raises(ValueError, match="no tyres are waiting"):
        session.leave_tyres()


def test_with_two_compounds_allowed_new_tyres_are_taken_to_be_the_other_one(tmp_path, le_mans_stop):
    time = FakeTime(mono_ns=le_mans_stop[0][0])
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    session.set_settings({"usable_tyres": ["RM", "RS"]})
    session.start()
    # two are allowed and nothing says which the race began on: nothing is taken at the start
    assert store.tyre_sets(session.session_id) == []
    session.set_tyres("RS", 1)
    notices = []
    session.on_change = notices.append
    replay(session, time, le_mans_stop)

    assert [(s.from_lap, s.compound, s.assumed) for s in store.tyre_sets(session.session_id)] == [
        (1, "RS", None), (4, "RM", "other")]
    assert any(note.startswith("new tyres taken to be Racing Medium, the other of the two") for note in notices)
    # likely enough not to be asked about; a tap puts it right if it was the same again
    assert session.tyres_asked_about() is None
    session.set_tyres("RS")
    assert [(s.from_lap, s.compound, s.assumed) for s in store.tyre_sets(session.session_id)] == [
        (1, "RS", None), (4, "RS", None)]


def test_with_one_compound_allowed_the_tyres_are_never_asked_about(tmp_path, le_mans_stop):
    time = FakeTime(mono_ns=le_mans_stop[0][0])
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    session.set_settings({"usable_tyres": ["RH"]})
    notices = []
    session.on_change = notices.append
    session.start()
    assert [(s.from_lap, s.compound, s.assumed) for s in store.tyre_sets(session.session_id)] == [
        (1, "RH", "only")]
    assert "tyres: Racing Hard, the only compound this race allows" in notices
    replay(session, time, le_mans_stop)

    assert [(s.from_lap, s.compound, s.assumed) for s in store.tyre_sets(session.session_id)] == [
        (1, "RH", "only"), (4, "RH", "only")]
    assert session.tyres_asked_about() is None and session.unassigned_tyre_change() is None


def test_tyres_entered_for_the_start_are_not_overridden_by_the_rules(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    session.set_settings({"usable_tyres": ["RH"]})
    session.set_tyres("RH", 1)
    session.start()
    assert [(s.from_lap, s.compound, s.assumed) for s in store.tyre_sets(session.session_id)] == [
        (1, "RH", None)]


def test_a_pick_one_lap_out_is_moved_to_the_lap_the_tyres_changed_on(tmp_path, le_mans_stop):
    time, store, session = joined_before_the_stop(tmp_path, le_mans_stop)
    replay(session, time, le_mans_stop[:600])
    # picked on the way in, and put on lap 3 because the position on the lap is unknown here
    session.set_tyres("RS", 1)
    session.set_tyres("RM")
    assert [s.from_lap for s in store.tyre_sets(session.session_id)] == [1, 3]
    replay(session, time, le_mans_stop[600:])

    assert [(s.from_lap, s.compound) for s in store.tyre_sets(session.session_id)] == [
        (1, "RS"), (4, "RM")]
    moved = [e.payload for e in store.events(session.session_id) if e.type == "tyre_set_moved"]
    assert [(m["from"], m["to"], m["reason"]) for m in moved] == [
        (3, 4, "matched to the tyre change seen in telemetry")]


def test_time_lost_at_a_stop_is_measured_and_taken_off_for_stops_still_needed(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    session.set_tyres("RM")
    drive(session, time, [(0, None), (1, None), (2, 90_000)] + [(n, 84_000) for n in range(3, 7)])
    session.set_tyres("RS", 7)
    last = drive(session, time, [(7, 100_000), (8, 104_000)] + [(n, 80_000) for n in range(9, 12)],
                 start_id=2000)

    # laps 6 and 7 are the stop: 204 s, against 84 s before and 80 s after
    assert session.stop_losses() == {(1, 7): 40_000}
    assert session.stop_loss_ms() == 40_000

    # without the fuel in the tank no stop can be said to be needed
    plain = session.outlook(last)
    assert (plain.stops_included, plain.pits, plain.stop_loss_ms) == (0, (), 40_000)

    # 80 l in a 100 l tank at 2 l a lap, with about 130 laps still to go
    outlook = session.outlook(last, fuel_level=80.0, fuel_capacity=100.0)
    stint = session.stint(outlook, 80.0, 100.0)
    assert outlook.stops_included == stint.stops_needed == 2
    assert outlook.pits == (40_000, 40_000)
    assert outlook.prediction.pit_loss_ms == 80_000
    # two stops cost a lap
    assert outlook.prediction.race_additional_laps == plain.prediction.race_additional_laps - 1
    # one stop fewer would not be enough
    one = predict(RaceState(outlook.remaining_ms, outlook.completed_laps,
                            outlook.current_lap_elapsed_ms), outlook.choice.pace_ms, (40_000,))
    assert 2.0 * one.race_additional_laps - 80.0 > 100.0


def test_planned_pit_stops_are_used_as_given(tmp_path):
    time = FakeTime()
    config = SessionConfig(duration_ms=3 * 3_600_000, planned_pit_losses_ms=(55_000,))
    store, session = new_session(tmp_path, time, config=config)
    session.set_tyres("RM")
    drive(session, time, [(0, None), (1, None), (2, 90_000)] + [(n, 84_000) for n in range(3, 7)])
    session.set_tyres("RS", 7)
    last = drive(session, time, [(7, 100_000), (8, 104_000)] + [(n, 80_000) for n in range(9, 12)],
                 start_id=2000)
    outlook = session.outlook(last, fuel_level=80.0, fuel_capacity=100.0)
    assert (outlook.stops_included, outlook.pits) == (0, (55_000,))


def test_required_tyres_and_minimum_stops_count_towards_the_stops_needed(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    session.set_settings({"required_tyres": ["RH", "RM", "RS"], "min_pit_stops": 4})
    last = drive(session, time, [(0, None), (1, None), (2, 90_000)]
                 + [(n, 84_000) for n in range(3, 8)])

    # nothing is known about the tyres on the car, so nothing is said about the required ones
    stint = session.stint(session.outlook(last), None, None)
    assert (stint.required_left, stint.stops_made, stint.min_stops_left) == (None, 0, 4)
    assert stint.stops_needed == 4

    session.set_tyres("RM", 1)
    stint = session.stint(session.outlook(last), None, None)
    assert stint.required_left == ("RH", "RS")
    # four stops still owed: the first of them by the end of the fourth lap from the last
    assert (stint.next_stop.by_lap, stint.next_stop.reason) == (
        stint.final_lap - 4, "the race rules")

    # a stop for softs: one compound and one stop fewer to go
    session.set_tyres("RS", 6)
    stint = session.stint(session.outlook(last), None, None)
    assert (stint.required_left, stint.stops_made, stint.min_stops_left) == (("RH",), 1, 3)
    assert stint.stops_needed == 3

    # with no minimum, the one compound left decides
    session.set_settings({"required_tyres": ["RH", "RM", "RS"]})
    stint = session.stint(session.outlook(last), None, None)
    assert (stint.stops_needed, stint.next_stop.by_lap) == (1, stint.final_lap - 1)

    # a compound waiting for a later lap has not been used yet
    session.set_tyres("RH", 8)
    assert session.stint(session.outlook(last), None, None).required_left == ("RH",)
    with pytest.raises(ValueError):
        session.set_settings({"required_tyres": ["XX"]})
    assert session.settings.required_tyres == ("RH", "RM", "RS")


def test_without_rules_nothing_is_demanded(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    last = drive(session, time, [(0, None), (1, None), (2, 90_000), (3, 84_000)])
    stint = session.stint(session.outlook(last), None, None)
    assert (stint.required_left, stint.min_stops_left, stint.stops_needed, stint.next_stop) == (
        (), 0, None, None)


def test_entered_stop_time_and_refuelling_speed_stand_in_until_a_stop_is_measured(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    session.set_tyres("RM")
    last = drive(session, time, [(0, None), (1, None), (2, 90_000)]
                 + [(n, 84_000) for n in range(3, 11)])

    # nothing entered and nothing measured: stops are needed but cannot be costed
    assert session.stop_model() == (None, None, False)
    assert session.outlook(last, fuel_level=82.0, fuel_capacity=100.0).stops_included == 0

    session.set_settings({"stop_loss_ms": 30_000, "refuel_lps": 4})
    assert session.stop_model() == (30_000, 4.0, False)
    outlook = session.outlook(last, fuel_level=82.0, fuel_capacity=100.0)
    stint = session.stint(outlook, 82.0, 100.0)
    # about 117 laps to go at 2 l a lap, against 82 l: two refuelling stops
    assert outlook.stops_included == stint.stops_needed == 2
    # the fuel still to go in, at 4 l a second, is time in the pits too
    assert outlook.refuel_ms == round(stint.fuel.short_by / 4 * 1000) > 30_000
    assert outlook.pits == (30_000 + outlook.refuel_ms // 2,) * 2
    assert outlook.prediction.pit_loss_ms == sum(outlook.pits)

    # with no refuelling speed only the fixed part is taken off
    session.set_settings({"stop_loss_ms": 30_000})
    slow = session.outlook(last, fuel_level=82.0, fuel_capacity=100.0)
    assert (slow.pits, slow.refuel_ms) == ((30_000, 30_000), 0)
    assert slow.prediction.race_additional_laps >= outlook.prediction.race_additional_laps


def test_a_measured_stop_replaces_the_entered_figures(tmp_path, le_mans_stop):
    time, store, session = joined_before_the_stop(tmp_path, le_mans_stop)
    session.set_settings({"stop_loss_ms": 45_000, "refuel_lps": 10})
    replay(session, time, le_mans_stop)
    (stop,) = store.pit_stops(session.session_id)
    assert stop.detail["fuel_seconds"] == 5.67

    # the refuelling rate is known as soon as the stop is seen: 16.96 l in 5.67 s
    base, rate, measured = session.stop_model()
    assert (base, measured) == (45_000, False)
    assert rate == pytest.approx(2.991, abs=0.001)

    # once laps around the stop are timed, its cost less the refuelling is the base
    lap = le_mans_stop[-1][0]
    session.on_sample(build_sample(240_000, 5, 269_975, received_ns=lap))
    session.on_sample(build_sample(260_000, 6, 253_417, received_ns=lap))
    base, rate, measured = session.stop_model()
    assert measured and base == 271_132 + 269_975 - 2 * 253_417 - 5_670


def test_tyre_sets_are_still_there_after_a_restart(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    session.set_tyres("IM")
    feed(session, time, [(0, None), (1, None), (2, 84_000)])
    store.close()

    reopened = Store(tmp_path / "sessions.db", wall_ms=time.wall_ms)
    resumed = SessionTracker.resume(reopened, session.session_id, time.mono_ns, time.wall_ms)
    resumed.set_tyres("W")
    assert [(s.from_lap, s.compound) for s in reopened.tyre_sets(session.session_id)] == [
        (1, "IM"), (2, "W")]


def test_outlook_at_the_end_of_the_capture(tmp_path, capture):
    time = FakeTime(mono_ns=capture[0][0])
    store, session = new_session(tmp_path, time)
    pipeline = replay(session, time, capture)

    outlook = session.outlook(pipeline.state.latest.packet_id)

    elapsed = elapsed_between(capture, START, -1)
    assert (outlook.status, outlook.elapsed_ms, outlook.remaining_ms) == (
        RUNNING, elapsed, 600_000 - elapsed)
    assert outlook.completed_laps == 2
    # 347 packets into lap 3
    assert outlook.current_lap_elapsed_ms == 347 * 1001 // 60 == 5_789
    # only lap 2 is a normal lap; the start lap is not used for pace
    assert (outlook.pace.eligible_laps, outlook.pace.rolling_ms) == (1, Fraction(91_000))
    assert (outlook.choice.source, outlook.choice.laps_used) == ("rolling", 1)
    # 419.3 s left: 85.2 s to finish lap 3, then 3 more laps of 91 s
    assert outlook.prediction.additional_laps == 4
    assert outlook.prediction.projected_total_laps == 6
    assert outlook.prediction.lap_in_progress_at_expiry is True
    assert outlook.prediction.race_total_laps == 7
    assert (outlook.fewest.additional_laps, outlook.most.additional_laps) == (4, 4)
    assert outlook.finished is False


def test_repeated_recent_packets_add_nothing(tmp_path, capture):
    time = FakeTime(mono_ns=capture[0][0])
    store, session = new_session(tmp_path, time)
    pipeline = TelemetryPipeline(on_sample=session.on_sample)

    # every packet arrives twice, and the 500 packets after each lap event a third time
    for index, (received_ns, datagram) in enumerate(capture):
        time.follow(received_ns)
        pipeline.feed(datagram, received_ns)
        pipeline.feed(datagram, received_ns)
        if index in (5600, 11000):
            for _, again in capture[index - 500:index]:
                pipeline.feed(again, received_ns)

    assert lap_rows(store, session.session_id) == [
        (1, 1, 83_900, "start", "telemetry"), (1, 2, 91_000, "normal", "telemetry"),
    ]
    assert pipeline.stats.accepted == len(capture)
    assert pipeline.stats.duplicates == len(capture)
    assert pipeline.stats.out_of_order == 1000
    assert event_types(store, session.session_id).count("session_started") == 1


def test_two_replays_into_fresh_databases_give_identical_records(tmp_path, capture):
    results = []
    for name in ("a.db", "b.db"):
        time = FakeTime(mono_ns=capture[0][0])
        store, session = new_session(tmp_path, time, name=name)
        replay(session, time, capture)
        results.append((store.laps(session.session_id), store.events(session.session_id),
                        store.session(session.session_id)))
    assert results[0] == results[1]


@pytest.mark.parametrize(
    "split", [1, 200, START, START + 1, 3000, LAP_1_DONE - 1, LAP_1_DONE, LAP_1_DONE + 1, 8000,
              LAP_2_DONE, LAP_2_DONE + 1])
def test_restart_at_any_point_loses_and_duplicates_nothing(tmp_path, capture, split):
    time = FakeTime(mono_ns=capture[0][0])
    store, session = new_session(tmp_path, time)
    session_id = session.session_id
    replay(session, time, capture[:split])
    store.close()

    # a new process: fresh pipeline, unrelated monotonic clock, wall clock carried on
    shift = 123_456_789_000
    time.follow(capture[split][0])
    later = FakeTime(mono_ns=time.mono + shift, wall_ms=time.wall)
    store = Store(tmp_path / "sessions.db", wall_ms=later.wall_ms)
    resumed = SessionTracker.resume(store, session_id, later.mono_ns, later.wall_ms)
    replay(resumed, later, capture[split:], shift)

    assert resumed.clock.status == RUNNING
    laps = store.laps(session_id)
    assert [(l.run, l.lap_number, l.duration_ms, l.kind, l.source) for l in laps] == [
        (1, 1, 83_900, "start", "telemetry"), (1, 2, 91_000, "normal", "telemetry"),
    ]
    # only a lap whose boundary was the first packet after the restart is unobserved
    assert [l.boundary_observed for l in laps] == [split != LAP_1_DONE, split != LAP_2_DONE]
    for lap, done in zip(laps, (LAP_1_DONE, LAP_2_DONE)):
        if lap.boundary_observed:
            assert lap.completed_elapsed_ms == pytest.approx(
                elapsed_between(capture, START, done), abs=1)
        else:
            assert lap.completed_elapsed_ms is None
    assert resumed.clock.elapsed_ms() == pytest.approx(elapsed_between(capture, START, -1), abs=1)

    stored = store.session(session_id)
    assert (stored.config.car, stored.config.track) == ("AMG GT3 '20", "Red Bull Ring")
    types = event_types(store, session_id)
    for once in ("session_started", "car_identified", "track_identified"):
        assert types.count(once) == 1
    assert types.count("lap_recorded") == 2
    assert types.count("session_recovered") == (1 if split > START else 0)
    assert "duplicate_lap_rejected" not in types
    started = next(e for e in store.events(session_id) if e.type == "session_started")
    assert started.payload["transition_observed"] is (split != START)


def test_five_minute_race_is_projected_and_finished_as_it_happened(tmp_path):
    """the lap events of a real five-minute race, as the tracker stored them."""
    time = FakeTime()
    store, session = new_session(tmp_path, time, SessionConfig(duration_ms=300_000))
    session.on_sample(build_sample(1_288_534, 0, received_ns=time.mono))
    session.on_sample(build_sample(1_288_535, 1, received_ns=time.mono))
    start_ns = time.mono
    seen = []
    race = [(1_293_088, 2, 75_934, 75_959), (1_298_208, 3, 85_340, 161_379),
            (1_302_944, 4, 78_929, 240_392), (1_307_403, 5, 74_324, 314_783)]
    for packet_id, lap_count, last_lap, at_ms in race:
        if at_ms > 300_000:
            time.mono = start_ns + 305_000 * 1_000_000
            late = session.outlook(packet_id - 580)
            # 305.000 s of real time is 304.695 s on the game's clock: past the five minutes
            assert (late.elapsed_ms, late.remaining_ms, late.finished) == (304_695, 0, False)
            assert (late.prediction.additional_laps, late.prediction.race_total_laps) == (0, 4)
        time.mono = start_ns + at_ms * 1_000_000
        session.on_sample(build_sample(packet_id, lap_count, last_lap, received_ns=time.mono))
        seen.append(session.outlook(packet_id))

    assert [l.completed_elapsed_ms for l in store.laps(session.session_id)] == [
        75_959, 161_379, 240_392, 314_783]
    after_1, after_2, after_3, after_4 = seen
    assert after_1.prediction is None                     # only the start lap so far
    assert (after_2.prediction.additional_laps, after_2.prediction.race_total_laps) == (1, 4)
    assert (after_3.prediction.additional_laps, after_3.prediction.race_total_laps) == (0, 4)
    assert (after_4.finished, after_4.completed_laps, after_4.prediction) == (True, 4, None)
    assert [o.finished for o in seen] == [False, False, False, True]

    # lap 2 took 5,120 packets and was timed at 85.340 s: packets / 60, not real time
    assert [o.clock_mode for o in seen] == [None, "game", "game", "game"]
    assert [l.ticks for l in store.laps(session.session_id)] == [4553, 5120, 4736, 4459]
    assert after_2.elapsed_ms == 161_379 * 1000 // 1001 == 161_217
    assert after_2.remaining_ms == 300_000 - 161_217
    calibrated = [e for e in store.events(session.session_id) if e.type == "clock_calibrated"]
    assert [e.payload for e in calibrated] == [
        {"mode": "game", "run": 1, "lap_number": 2, "duration_ms": 85_340, "ticks": 5120}]
    assert store.session(session.session_id).clock_mode == "game"


def test_game_clock_applies_to_the_current_lap_estimate_and_survives_a_restart(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, SessionConfig(duration_ms=8 * 3_600_000))
    session.on_sample(build_sample(1000, 0, received_ns=time.mono))
    session.on_sample(build_sample(1001, 1, received_ns=time.mono))
    time.advance_ms(75_075)
    session.on_sample(build_sample(1001 + 4500, 2, 75_000, received_ns=time.mono))
    time.advance_ms(75_075)
    session.on_sample(build_sample(1001 + 9000, 3, 75_000, received_ns=time.mono))
    assert session.clock_mode == "game"

    # 6,000 packets into lap 3: 100.1 s of real time, 100.0 s on the game's clock
    time.advance_ms(100_100)
    outlook = session.outlook(1001 + 9000 + 6000)
    assert outlook.current_lap_elapsed_ms == 100_000
    assert outlook.elapsed_ms == 250_250 * 1000 // 1001 == 250_000
    store.close()

    store = Store(tmp_path / "sessions.db", wall_ms=time.wall_ms)
    resumed = SessionTracker.resume(store, session.session_id, time.mono_ns, time.wall_ms)
    assert (resumed.clock_mode, resumed.clock.elapsed_ms()) == ("game", 250_000)
    # over eight hours the game's clock is 28.8 s behind real time
    time.advance_ms(8 * 3_600_000 - 250_250)
    assert resumed.clock.remaining_ms() == 28_772


def test_laps_that_disagree_about_the_clock_fall_back_to_real_time(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    messages = []
    session.on_change = messages.append
    session.on_sample(build_sample(1000, 0, received_ns=time.mono))
    session.on_sample(build_sample(1001, 1, received_ns=time.mono))
    for lap_count, packet_id, last_lap in ((2, 5501, 75_000), (3, 10_001, 75_000), (4, 14_501, 75_075)):
        time.advance_ms(75_075)
        session.on_sample(build_sample(packet_id, lap_count, last_lap, received_ns=time.mono))

    assert session.clock_mode == "conflict"
    assert session.clock.elapsed_ms() == 3 * 75_075
    assert messages[-1] == "clock: lap times disagree about the game's clock; using real time"
    modes = [e.payload["mode"] for e in store.events(session.session_id) if e.type == "clock_calibrated"]
    assert modes == ["game", "conflict"]


# starting the clock

def test_session_armed_during_a_race_joins_it_at_the_next_lap(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    feed(session, time, [(5, 90_000)])
    assert session.clock.status == NOT_STARTED
    assert session.armed_lap_count == 5
    assert store.laps(session.session_id) == []

    feed(session, time, [(6, 91_000), (7, 92_000)])
    assert session.clock.status == RUNNING
    assert lap_rows(store, session.session_id) == [
        (1, 5, 91_000, "normal", "telemetry"), (1, 6, 92_000, "normal", "telemetry")]
    # five laps had gone when it joined, taken to be as long as the one just ended
    assert session.clock.elapsed_ms() == 5 * 91_000 + 90_000


def test_off_track_packets_do_not_arm_or_start_anything(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    feed(session, time, [(-1, None), (0, None), (-1, None), (1, None)])
    assert session.clock.status == RUNNING
    assert session.clock.elapsed_ms() == 0


def test_clock_can_still_be_started_by_hand(tmp_path, capture):
    time = FakeTime(mono_ns=capture[0][0])
    store, session = new_session(tmp_path, time)
    time.follow(capture[6000][0])
    session.start()
    replay(session, time, capture[6000:])

    laps = store.laps(session.session_id)
    assert [(l.lap_number, l.duration_ms, l.kind) for l in laps] == [(2, 91_000, "normal")]
    assert laps[0].completed_elapsed_ms == elapsed_between(capture, 6000, LAP_2_DONE)
    started = next(e for e in store.events(session.session_id) if e.type == "session_started")
    assert started.payload["trigger"] == "manual"


def test_ended_session_ignores_telemetry(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    feed(session, time, [(0, None), (1, None), (2, 90_000)])
    session.end()
    feed(session, time, [(3, 91_000)])

    assert lap_rows(store, session.session_id) == [(1, 1, 90_000, "start", "telemetry")]
    assert session.clock.status == ENDED
    assert store.running_session() is None
    assert store.session(session.session_id).clock.ended_elapsed_ms == 90_000


def test_clock_adjustment_is_persisted_and_audited(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    session.start()
    time.advance_ms(10_000)
    session.adjust_clock(-1_250)

    assert session.clock.elapsed_ms() == 8_750
    assert store.session(session.session_id).clock.adjust_ms == -1_250
    event = store.events(session.session_id)[-1]
    # stored times are real time since the start; the shift applies to the displayed clock
    assert (event.type, event.payload, event.elapsed_ms) == (
        "clock_adjusted", {"delta_ms": -1_250}, 10_000)


# car and track

def test_unknown_car_code_is_stored_without_a_made_up_name(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    messages = []
    session.on_change = messages.append
    packet = decode(build_plain(packet_id=1, lap_count=0, car_code=987_654))
    session.on_sample(TelemetrySample(packet, time.mono, 0, False))

    stored = store.session(session.session_id)
    assert (stored.car_code, stored.config.car, session.car) == (987_654, "", None)
    assert messages == ["car: unknown (code 987654)"]
    assert store.events(session.session_id)[-1].payload == {"car_code": 987_654, "name": None}


def test_car_change_is_logged(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    for packet_id, code in ((1, 3531), (2, 3531), (3, 24)):
        packet = decode(build_plain(packet_id=packet_id, lap_count=0, car_code=code))
        session.on_sample(TelemetrySample(packet, time.mono, 0, False))

    assert event_types(store, session.session_id) == [
        "session_created", "car_identified", "car_changed", "car_identified"]
    assert store.session(session.session_id).config.car == "Nissan 180SX Type X '96"


def test_track_stays_unidentified_when_nothing_matches(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    feed(session, time, [(0, None), (1, None), (2, 90_000), (3, 91_000)])
    assert (session.track, store.session(session.session_id).track_id) == (None, None)
    assert "track_identified" not in event_types(store, session.session_id)


# recovery and interruptions

def test_recovery_records_how_long_the_tracker_was_away(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    feed(session, time, [(0, None), (1, None), (1, None)])
    store.close()

    later = FakeTime(mono_ns=42, wall_ms=time.wall + 75_000)
    store = Store(tmp_path / "sessions.db", wall_ms=later.wall_ms)
    resumed = SessionTracker.resume(store, session.session_id, later.mono_ns, later.wall_ms)

    assert resumed.clock.elapsed_ms() == 90_000 + 75_000
    event = store.events(session.session_id)[-1]
    assert event.type == "session_recovered"
    assert event.payload == {"not_seen_alive_for_ms": 75_000, "lap_count": 1, "run": 1}


def test_lap_finished_while_the_tracker_was_down_is_recorded_once(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    feed(session, time, [(0, None), (1, None), (2, 84_000), (3, 91_000)])
    store.close()

    later = FakeTime(mono_ns=42, wall_ms=time.wall + 300_000)
    store = Store(tmp_path / "sessions.db", wall_ms=later.wall_ms)
    resumed = SessionTracker.resume(store, session.session_id, later.mono_ns, later.wall_ms)
    for packet_id in (18_000, 18_001, 18_002):
        resumed.on_sample(build_sample(packet_id, 6, last_lap=92_000, received_ns=later.mono))

    assert lap_rows(store, session.session_id) == [
        (1, 1, 84_000, "start", "telemetry"), (1, 2, 91_000, "normal", "telemetry"),
        (1, 3, None, "normal", "missing"), (1, 4, None, "normal", "missing"),
        (1, 5, 92_000, "normal", "telemetry"),
    ]
    assert [l.completed_elapsed_ms for l in store.laps(session.session_id)][2:] == [None] * 3


def test_game_session_restart_continues_in_a_new_run_without_restarting_the_clock(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    feed(session, time, [(0, None), (1, None), (2, 84_000), (3, 91_000),
                         (0, None), (1, None), (2, 85_000), (3, 90_800)])

    assert lap_rows(store, session.session_id) == [
        (1, 1, 84_000, "start", "telemetry"), (1, 2, 91_000, "normal", "telemetry"),
        (2, 1, 85_000, "start", "telemetry"), (2, 2, 90_800, "normal", "telemetry"),
    ]
    types = event_types(store, session.session_id)
    assert (types.count("game_session_restarted"), types.count("session_started")) == (1, 1)
    assert session.clock.elapsed_ms() == 6 * 90_000
    assert session.outlook().completed_laps == 4


def test_telemetry_interruptions_are_logged(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    session.start()
    pipeline = TelemetryPipeline(on_sample=session.on_sample)

    def packet(packet_id):
        pipeline.feed(build_datagram(packet_id=packet_id, lap_count=3, car_code=3531), time.mono)

    packet(1000)
    time.advance_ms(17)
    packet(1001)
    time.advance_ms(10_000)
    packet(1600)                       # 598 packets never arrived
    time.advance_ms(4_000)
    packet(1601)                       # silence with no ids missing
    time.advance_ms(60_000)
    packet(7)                          # the game was restarted

    events = [(e.type, e.payload) for e in store.events(session.session_id)][3:]
    assert events == [
        ("telemetry_gap", {"missed_packets": 598, "packet_id": 1600}),
        ("telemetry_silence", {"silent_ms": 4_000, "packet_id": 1601}),
        ("telemetry_stream_restarted", {"packet_id": 7}),
        ("telemetry_silence", {"silent_ms": 60_000, "packet_id": 7}),
    ]
    assert store.laps(session.session_id) == []


def test_liveness_is_recorded_every_few_seconds_not_every_packet(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    session.start()
    touches = []
    original = store.touch
    store.touch = lambda session_id: (touches.append(time.mono), original(session_id))
    for n in range(60 * 12):
        session.on_sample(build_sample(1000 + n, 3, received_ns=time.mono))
        time.mono += TICK_NS

    assert len(touches) == 3
    assert store.session(session.session_id).last_alive_wall_ms is not None


# outlook

def test_outlook_before_the_start_has_no_times_and_no_projection(tmp_path):
    store, session = new_session(tmp_path, FakeTime())
    outlook = session.outlook()
    assert (outlook.status, outlook.elapsed_ms, outlook.remaining_ms) == (NOT_STARTED, None, None)
    assert (outlook.completed_laps, outlook.prediction, outlook.fewest) == (0, None, None)


def test_outlook_uses_the_expected_lap_time_until_a_lap_is_timed(tmp_path):
    time = FakeTime()
    config = SessionConfig(duration_ms=3_600_000, expected_lap_ms=100_000)
    store, session = new_session(tmp_path, time, config)
    session.on_sample(build_sample(1000, 0, received_ns=time.mono))
    session.on_sample(build_sample(1001, 1, received_ns=time.mono))
    time.advance_ms(20_020)

    outlook = session.outlook(1001 + 1200)

    assert outlook.choice.source == "expected"
    assert outlook.current_lap_elapsed_ms == 20_020
    # 3,579,980 ms left: 79,980 to finish lap 1, then 35 laps of 100 s
    assert outlook.prediction.additional_laps == 36
    assert outlook.prediction.projected_total_laps == 36


def test_outlook_without_any_pace_gives_no_projection(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    feed(session, time, [(0, None), (1, None)])
    outlook = session.outlook(1001)
    assert (outlook.choice.pace_ms, outlook.prediction, outlook.fewest, outlook.most) == (
        None, None, None, None)
    assert outlook.remaining_ms == 600_000


def test_outlook_gives_a_range_across_recent_lap_times(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, SessionConfig(duration_ms=2 * 3_600_000))
    feed(session, time, [(0, None), (1, None), (2, 84_000), (3, 90_000), (4, 96_000), (5, 93_000)],
         lap_ms=0)

    outlook = session.outlook(1005)

    assert outlook.pace.rolling_ms == Fraction(93_000)
    assert outlook.current_lap_elapsed_ms == 0
    assert outlook.prediction.additional_laps == 7_200_000 // 93_000 == 77
    assert (outlook.fewest.additional_laps, outlook.most.additional_laps) == (75, 80)
    assert outlook.fewest.pace_ms == 96_000 and outlook.most.pace_ms == 90_000


def test_outlook_gives_a_range_when_lap_progress_is_unknown(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, SessionConfig(duration_ms=1_000_000))
    feed(session, time, [(0, None), (1, None), (2, 84_000), (3, 100_000)], lap_ms=0)
    store.close()

    store = Store(tmp_path / "sessions.db", wall_ms=time.wall_ms)
    resumed = SessionTracker.resume(store, session.session_id, time.mono_ns, time.wall_ms)
    resumed.on_sample(build_sample(5000, 3, last_lap=100_000, received_ns=time.mono))
    outlook = resumed.outlook(5000)

    assert outlook.current_lap_elapsed_ms is None
    assert outlook.prediction is None
    assert (outlook.fewest.additional_laps, outlook.most.additional_laps) == (10, 11)


def test_outlook_counts_only_the_planned_pit_stops_still_to_come(tmp_path):
    time = FakeTime()
    config = SessionConfig(duration_ms=2 * 3_600_000, planned_pit_losses_ms=(60_000, 60_000))
    store, session = new_session(tmp_path, time, config)
    feed(session, time, [(0, None), (1, None), (2, 84_000), (3, 90_000)], lap_ms=0)

    assert session.outlook(1003).prediction.pit_loss_ms == 120_000
    assert session.outlook(1003).prediction.additional_laps == (7_200_000 - 120_000) // 90_000

    store.add_pit_stop(session.session_id, 63_500, "manual")
    after = session.outlook(1003).prediction
    assert after.pit_loss_ms == 60_000
    assert after.additional_laps == (7_200_000 - 60_000) // 90_000


def test_outlook_at_a_manual_pace_and_other_modes(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, SessionConfig(duration_ms=3_600_000, rolling_window=2))
    feed(session, time, [(0, None), (1, None), (2, 84_000), (3, 90_000), (4, 92_000), (5, 94_000)],
         lap_ms=0)

    assert session.outlook(1005).choice.pace_ms == 93_000
    assert session.outlook(1005, mode="overall").choice.pace_ms == 92_000
    assert session.outlook(1005, mode="last").choice.pace_ms == 94_000
    manual = session.outlook(1005, mode="manual", manual_pace_ms=135_000)
    assert manual.choice.source == "manual"
    assert manual.prediction.additional_laps == 3_600_000 // 135_000


def test_excluding_a_lap_changes_the_pace_used(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    feed(session, time, [(0, None), (1, None), (2, 84_000), (3, 90_000), (4, 130_000)], lap_ms=0)
    assert session.outlook(1004).pace.rolling_ms == Fraction(110_000)

    slow = store.laps(session.session_id)[-1]
    store.set_lap_excluded(slow.id, True, "spin")
    assert session.outlook(1004).pace.rolling_ms == Fraction(90_000)
    assert session.outlook(1004).completed_laps == 3


# a round track of 300 m radius, lapped in about a minute at 31.4 m/s

RADIUS = 300.0
PACE = 31.4


class RoundTrack:
    """drives a session round a circle, one packet at a time."""

    def __init__(self, session, time):
        self.session, self.time = session, time
        self.packet_id = 5000
        self.lap = 0
        self.angle = 0.0
        self.lap_started = self.packet_id
        self.fuel = 100.0
        self._send(0.0, 0.0, None)
        self.lap = 1
        self._send(0.0, PACE, None)

    def _send(self, extra_radius, speed, last_lap):
        self.packet_id += 1
        radius = RADIUS + extra_radius
        packet = decode(build_plain(
            packet_id=self.packet_id, lap_count=self.lap, speed_mps=speed, fuel_level=self.fuel,
            last_lap_raw=-1 if last_lap is None else last_lap, tyre_temps=(70.0, 71.0, 66.0, 67.0),
            position=(radius * math.cos(self.angle), 0.0, radius * math.sin(self.angle))))
        self.time.follow(self.packet_id * TICK_NS)
        self.session.on_sample(TelemetrySample(packet, self.packet_id * TICK_NS, 0, False))

    def lap_of(self, detour=None, speed=PACE):
        """one lap. detour is (from, to, extra radius, speed) with from and to as shares of a lap.

        a detour that runs to 1.0 is still under way on the packet that starts the next lap.
        """
        while True:
            share = self.angle / (2 * math.pi)
            away = detour is not None and detour[0] <= share < detour[1]
            now = detour[3] if away else speed
            self.angle += now * (1001 / 60000) / RADIUS
            if self.angle >= 2 * math.pi:
                self.angle -= 2 * math.pi
                self.lap += 1
                self.fuel -= 2.0
                ticks = self.packet_id + 1 - self.lap_started
                self.lap_started = self.packet_id + 1
                still_away = detour is not None and detour[1] >= 1.0
                self._send(detour[2] if still_away else 0.0, detour[3] if still_away else speed,
                           round(ticks * 1001 / 60))
                return
            self._send(detour[2] if away else 0.0, now, None)


def test_sectors_are_timed_once_a_lap_has_given_the_racing_line(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    notices = []
    session.on_change = notices.append
    track = RoundTrack(session, time)
    track.lap_of()
    track.lap_of()
    # the third lap is slower in its middle third only
    track.lap_of(detour=(1 / 3, 2 / 3, 0.0, PACE * 0.8))

    assert "sectors: lap 1 is the racing line, 3 sectors" in notices
    first, second, third = store.laps(session.session_id)
    # 60 s a lap: three sectors of 20 s, on the lap the line came from and the one after
    for lap in (first, second):
        assert lap.sectors["ms"] == pytest.approx([20_010, 20_010, 20_010], abs=40)
        assert lap.sectors["flags"] == [[], [], []]
    assert third.sectors["ms"] == pytest.approx([20_010, 25_010, 20_010], abs=60)
    assert sum(third.sectors["ms"]) == pytest.approx(third.duration_ms, abs=2)

    (stint,) = session.stints()
    assert (stint.run, stint.from_lap, stint.compound, stint.current) == (1, 1, None, True)
    # the start lap's first sector is left out, so lap 2 has two sectors to compare
    assert [cell.verdict for cell in stint.delta.laps[0].sectors] == ["start", "first", "first"]
    assert [cell.verdict for cell in stint.delta.laps[1].sectors] == ["first", "same", "same"]
    assert [cell.verdict for cell in stint.delta.laps[2].sectors] == ["same", "lost", "same"]
    assert stint.delta.laps[2].verdict == "lost"


def test_a_slow_excursion_off_the_line_marks_its_sector_and_nothing_else(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    track = RoundTrack(session, time)
    track.lap_of()
    # 12 m off the line at half speed for a twentieth of the lap, in the second sector
    track.lap_of(detour=(0.45, 0.50, 12.0, PACE * 0.5))
    # 12 m off the line at full speed is just another line
    track.lap_of(detour=(0.45, 0.50, 12.0, PACE))
    # 5 m off the line and slow is on the track
    track.lap_of(detour=(0.45, 0.50, 5.0, PACE * 0.5))

    flags = [lap.sectors["flags"] for lap in store.laps(session.session_id)]
    assert flags == [[[], [], []], [[], ["off"], []], [[], [], []], [[], [], []]]
    assert store.pit_stops(session.session_id) == [] and not session.in_pit
    (stint,) = session.stints()
    assert [cell.verdict for cell in stint.delta.laps[1].sectors] == ["first", "off", "same"]


def test_a_pit_lane_followed_at_the_limiter_is_a_stop_seen_by_position(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    session.set_settings({"min_pit_stops": 2})
    notices = []
    session.on_change = notices.append
    track = RoundTrack(session, time)
    for _ in range(3):
        track.lap_of()
    # a road 20 m inside the track for the last tenth of the lap and the first twentieth
    # of the next, driven at 20 m/s: 280 m of it
    track.lap_of(detour=(0.9, 1.0, -20.0, 20.0))
    assert session.in_pit
    track.lap_of(detour=(0.0, 0.05, -20.0, 20.0))
    assert not session.in_pit

    (stop,) = store.pit_stops(session.session_id)
    assert (stop.source, stop.run, stop.lap_number) == ("telemetry", 1, 5)
    assert (stop.detail["seen_by"], stop.detail["no_service"]) == ("position", True)
    # 0.15 of a 1885 m lap at 20 m/s is 14.1 s, against 9.0 s on the racing line
    assert stop.detail["lane_ms"] == pytest.approx(14_100, abs=300)
    assert stop.detail["lane_loss_ms"] == pytest.approx(5_100, abs=400)
    assert notices[-2:] == ["in the pit lane", notices[-1]] and "back on track" in notices[-1]

    laps = store.laps(session.session_id)
    assert laps[3].sectors["flags"] == [[], [], ["pit"]]
    assert laps[4].sectors["flags"] == [["pit"], [], []]
    # the stop counts towards the race's minimum, and its two laps stay out of pace
    stint = session.stint(session.outlook(track.packet_id), track.fuel, 100.0)
    assert (stint.stops_made, stint.min_stops_left) == (1, 1)
    assert session.outlook(track.packet_id).pace.eligible_laps == 2


def test_a_long_slow_trip_through_the_run_off_is_not_a_pit_stop(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    notices = []
    session.on_change = notices.append
    track = RoundTrack(session, time)
    for _ in range(2):
        track.lap_of()
    # 20 m off the line at 20 m/s for 280 m in the middle of the lap: it looks like a pit
    # road, but nothing was done to the car and the finish line was not passed
    track.lap_of(detour=(0.40, 0.55, 20.0, 20.0))
    assert store.pit_stops(session.session_id) == [] and not session.in_pit
    assert any("not counted as a pit stop" in n for n in notices)
    # the sectors it touched are still left out of the stint delta
    assert store.laps(session.session_id)[2].sectors["flags"] == [[], ["off"], []]


def test_race_time_on_each_set_of_tyres(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    session.set_tyres("RM")
    last = drive(session, time, [(0, None), (1, None)] + [(n, 80_000) for n in range(2, 8)])
    session.set_tyres("RS", 4)
    medium, soft = store.tyre_sets(session.session_id)
    times = session.set_times()
    # laps 1 to 3 on mediums: 240 s. softs from the end of lap 3 until now, three laps later
    assert times == {medium.id: 240_000, soft.id: 240_000}
    time.advance_ms(30_000)
    assert session.set_times()[soft.id] == 270_000
    # a set waiting for a later lap has no time yet
    session.set_tyres("RH", 8)
    assert session.set_times()[store.tyre_sets(session.session_id)[2].id] == 0
    assert last


def test_a_stint_length_is_suggested_from_the_pace_on_the_set(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    session.set_tyres("RM")
    session.set_tyre_life("RM", 3)
    track = RoundTrack(session, time)
    for _ in range(4):
        track.lap_of()
    # past the entered three laps with nothing lost: good for longer
    assert session.suggested_tyre_life() == (6, "no fade yet")

    # then three laps each a good deal slower than the three before
    for slower in (0.97, 0.94, 0.91):
        track.lap_of(speed=PACE * slower)
    (stint,) = session.stints()
    assert (stint.delta.fading_since, stint.delta.fading_by) == (5, "laps")
    assert session.suggested_tyre_life() == (4, "fading")

    # a fresh set of the same compound takes its cue from the one that faded
    session.set_tyres("RM", 8)
    assert session.suggested_tyre_life() == (4, "earlier set")
    session.set_tyre_life("RM", 4)
    assert session.suggested_tyre_life() is None


# a sleeping computer


def test_time_asleep_is_added_back_to_the_clock_when_the_game_agrees(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    notices = []
    session.on_change = notices.append
    feed(session, time, [(0, None), (1, None)], lap_ms=1_000)
    session.on_sample(build_sample(1002, 1, received_ns=time.mono))
    # the computer sleeps for five minutes: the wall clock moves, the monotonic one does not,
    # and the game goes on counting packets
    time.wall += 300_000
    time.advance_ms(2_000)
    session.on_sample(build_sample(1002 + 18_100, 1, missed=18_099, received_ns=time.mono))

    assert session.clock.elapsed_ms() == 2_000 + 300_000
    event = [e for e in store.events(session.session_id) if e.type == "computer_slept"][0]
    assert event.payload == {"asleep_ms": 300_000, "missed_packets": 18_099,
                             "packet_id": 1002 + 18_100}
    assert any("asleep for 300 s" in notice for notice in notices)
    # and only once
    time.advance_ms(1_000)
    session.on_sample(build_sample(1002 + 18_160, 1, missed=59, received_ns=time.mono))
    assert session.clock.elapsed_ms() == 303_000


def test_a_wall_clock_that_jumps_with_no_packets_missing_moves_nothing(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    feed(session, time, [(0, None), (1, None)], lap_ms=1_000)
    # someone sets the system clock an hour on; telemetry never stopped
    time.wall += 3_600_000
    time.advance_ms(17)
    session.on_sample(build_sample(1002, 1, received_ns=time.mono))
    assert session.clock.elapsed_ms() == 17
    assert "computer_slept" not in event_types(store, session.session_id)


def test_packets_lost_on_the_network_with_the_clocks_agreeing_move_nothing(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    feed(session, time, [(0, None), (1, None)], lap_ms=1_000)
    # ten seconds of packets never arrive, and ten seconds pass on both clocks
    time.advance_ms(10_000)
    session.on_sample(build_sample(1002 + 600, 1, missed=599, received_ns=time.mono))
    assert session.clock.elapsed_ms() == 10_000
    assert "computer_slept" not in event_types(store, session.session_id)


def test_the_clock_is_moved_on_by_no_more_than_the_game_counted(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time, config=THREE_HOURS)
    feed(session, time, [(0, None), (1, None)], lap_ms=1_000)
    # the wall clock says ten minutes, the game only counted one
    time.wall += 600_000
    time.advance_ms(1_000)
    session.on_sample(build_sample(1002 + 3_600, 1, missed=3_599, received_ns=time.mono))
    assert session.clock.elapsed_ms() == 1_000 + 3_599 * 1001 // 60
