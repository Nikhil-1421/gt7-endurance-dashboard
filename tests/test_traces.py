"""lap traces and the live delta against a reference lap."""

import asyncio
import dataclasses
import math
import sqlite3

import pytest

from builders import FakeTime, build_plain
from gt7endurance.storage.store import SessionConfig, Store
from gt7endurance.telemetry.packet import decode
from gt7endurance.tracking.delta import LOST_M, LiveDelta, ReferenceLap, began_at, same_road
from gt7endurance.tracking.session import SessionTracker
from gt7endurance.tracking.trace import LapTrace, TraceRecorder
from test_game_sectors import datagram, flying_lap, recording, send, tracker

TICK_MS = 1001 / 60


def packet(packet_id, x=0.0, z=0.0, **values):
    return decode(build_plain(packet_id=packet_id, position=(x, 1.5, z), **values))


def circle_trace(packets=3000, radius=400.0, stretch=None):
    """a lap of a round track; stretch=(start, end, factor) is driven that many times slower."""
    angles, tick, ticks = [], 0, []
    for i in range(packets):
        slow = stretch[2] if stretch and stretch[0] <= i < stretch[1] else 1
        for part in range(slow):
            angles.append(2 * math.pi * (i + part / slow) / packets)
            ticks.append(tick)
            tick += 1
    count = len(ticks)
    return LapTrace(
        tuple(ticks), tuple(radius * math.cos(a) for a in angles), (0.0,) * count,
        tuple(radius * math.sin(a) for a in angles), (50.0,) * count, (7000,) * count,
        (255,) * count, (0,) * count, (4,) * count)


def test_a_trace_comes_back_from_storage_bit_for_bit():
    recorder = TraceRecorder()
    recorder.lap_started(1000)
    values = [(1000, 12.345678, -987.654321, 61.23456, 7250.4, 255, 0, 5),
              (1001, 13.0000001, -986.5, 61.3, 7260.6, 200, 0, 5),
              # two packets never arrived
              (1004, 16.125, -983.0625, 0.0, 900.0, 0, 255, 0)]
    for packet_id, x, z, speed, rpm, throttle, brake, gear in values:
        recorder.add(packet(packet_id, x, z, speed_mps=speed, engine_rpm=rpm, throttle=throttle,
                            brake=brake, gears=gear))
    trace = recorder.take()

    assert trace.ticks == (0, 1, 4) and trace.missed == 2 and len(trace) == 3
    assert (trace.rpm, trace.throttle, trace.brake, trace.gear) == (
        (7250, 7261, 900), (255, 200, 0), (0, 0, 255), (5, 5, 0))
    # as the game sent them: single-precision numbers, kept exactly
    assert trace.x == tuple(packet(0, x=v[1]).position[0] for v in values)
    assert LapTrace.decode(trace.encode()) == trace
    # the recorder is ready for the next lap only once told it has begun
    assert recorder.take() is None


def test_a_lap_not_seen_from_its_start_has_no_trace():
    recorder = TraceRecorder()
    recorder.add(packet(5))
    assert recorder.take() is None
    recorder.lap_started(10)
    recorder.add(packet(9))
    recorder.lost()
    recorder.add(packet(11))
    assert recorder.take() is None


def test_a_real_lap_is_stored_small_and_whole():
    rows, meta = recording("trial_mountain_circuit")
    _, lap = flying_lap(rows, meta)
    recorder = TraceRecorder()
    recorder.lap_started(0)
    for n, row in enumerate(lap):
        recorder.add(decode(build_plain(
            packet_id=n, position=(float(row["x"]), float(row["y"]), float(row["z"])),
            speed_mps=float(row["speed_kmh"]) / 3.6, engine_rpm=float(row["rpm"]),
            throttle=round(float(row["throttle"]) * 255), brake=round(float(row["brake"]) * 255),
            gears=int(row["gear"]))))
    trace = recorder.take()
    packed = trace.encode()
    assert len(trace) == len(lap) == 9001 and trace.missed == 0
    # two and a half minutes of driving, every packet
    assert len(packed) < 80_000
    assert LapTrace.decode(packed) == trace
    with pytest.raises(ValueError):
        LapTrace.decode(b"nope" + packed[4:])


def test_ahead_and_behind_are_read_at_the_place_the_car_is():
    reference = ReferenceLap.of(circle_trace(), 3000)
    live = LiveDelta(reference)
    # the same lap again is level all the way round
    lap = circle_trace()
    live.lap_started()
    assert all(abs(live.update(t, x, z)) < 0.01 for t, x, z in zip(lap.ticks, lap.x, lap.z))

    # a lap that crawls through one stretch loses exactly that time, there and nowhere else
    slow = circle_trace(stretch=(1000, 1200, 3))
    live.lap_started()
    seen = [live.update(t, x, z) for t, x, z in zip(slow.ticks, slow.x, slow.z)]
    assert max(abs(v) for v in seen[:1000]) < 0.01
    assert seen[1000 + 300] == pytest.approx(200, abs=0.5)
    assert seen[-1] == pytest.approx(400, abs=0.01) and seen[1600:] == pytest.approx([400] * len(seen[1600:]), abs=0.01)

    # and a lap on a different line through the same places is still read by place
    wide = circle_trace(radius=405.0)
    live.lap_started()
    assert all(abs(live.update(t, x, z)) < 0.5 for t, x, z in zip(wide.ticks, wide.x, wide.z))


def test_a_lap_that_began_part_way_round_is_read_over_the_road_it_has_driven():
    reference = ReferenceLap.of(circle_trace(), 3000)
    lap = circle_trace()

    def driven_from(first, packets, pace=1):
        """the delta at each packet of a lap begun at this packet of the round."""
        live = LiveDelta(reference)
        began = began_at(reference, lap.x[first], lap.z[first])
        return began, [live.update(n * pace, lap.x[(first + n) % 3000], lap.z[(first + n) % 3000], began)
                       for n in range(packets)]

    # at the line, a packet either side of it included: read as it always was
    assert [driven_from(first, 1)[0] for first in (0, 2, 2998)] == [0.0, 0.0, 0.0]
    # out of the pits a tenth of the way round, at the reference lap's pace: level, where
    # a reading from the line would have it 300 packets ahead
    began, seen = driven_from(300, 2700)
    assert began == pytest.approx(300, abs=0.01) and max(abs(v) for v in seen) < 0.01
    # from a grid 90 packets short of the line: level before the line and after it
    began, seen = driven_from(2910, 1500)
    assert began == pytest.approx(-90, abs=0.01) and max(abs(v) for v in seen) < 0.01
    # a rolling start let go 4% round, at half the pace: behind by as long again
    began, seen = driven_from(120, 1000, pace=2)
    assert seen[500] == pytest.approx(500, abs=0.01)
    # and a lap begun somewhere that is not this road has no reading
    assert began_at(reference, 600.0, 0.0) is None


def test_two_laps_are_of_one_road_by_where_they_went():
    reference = ReferenceLap.of(circle_trace(), 3000)
    # a slower lap on another line round the same track
    assert same_road(ReferenceLap.of(circle_trace(packets=3300, radius=405.0), 3300), reference)
    # a road of another size, and one of the same size somewhere else
    assert not same_road(ReferenceLap.of(circle_trace(radius=500.0), 3000), reference)
    elsewhere = circle_trace()
    moved = dataclasses.replace(elsewhere, x=tuple(x + 300 for x in elsewhere.x))
    assert not same_road(ReferenceLap.of(moved, 3000), reference)


def test_off_the_reference_laps_path_there_is_no_delta_until_the_car_is_back():
    reference = ReferenceLap.of(circle_trace(), 3000)
    live = LiveDelta(reference)
    live.lap_started()
    assert live.update(0, 400.0, 0.0) == pytest.approx(0, abs=0.01)
    away = 400.0 + LOST_M + 20
    assert all(live.update(t, away, 0.0) is None for t in range(1, 80))
    # back on the path a third of the way round, found again without being told where
    x, z = 400 * math.cos(2 * math.pi / 3), 400 * math.sin(2 * math.pi / 3)
    found = [live.update(1100 + t, x, z) for t in range(40)]
    assert found[-1] == pytest.approx(1100 + 39 - 1000, abs=0.5)
    # never told that a lap began: nothing until the path is searched
    lost = LiveDelta(reference)
    lost.lost()
    assert lost.update(1000, x, z) == pytest.approx(0, abs=0.5)


def test_a_lap_with_too_much_missing_is_no_reference():
    whole = circle_trace()
    keep = [i for i in range(len(whole)) if not 500 <= i < 700]
    holed = LapTrace(*(tuple(column[i] for i in keep) for column in (
        whole.ticks, whole.x, whole.y, whole.z, whole.speed, whole.rpm, whole.throttle,
        whole.brake, whole.gear)))
    with pytest.raises(ValueError):
        ReferenceLap.of(holed, 3000)
    # nor is one that stops well short of the lap's end
    short = LapTrace(*(column[:2800] for column in (
        whole.ticks, whole.x, whole.y, whole.z, whole.speed, whole.rpm, whole.throttle,
        whole.brake, whole.gear)))
    with pytest.raises(ValueError):
        ReferenceLap.of(short, 3000)


def slowed(lap, start, end):
    """the same lap with every packet of one stretch sent twice: that stretch at half speed."""
    return lap[:start] + [row for row in lap[start:end] for _ in range(2)] + lap[end:]


def race(folder, slow_from, slow_to, laps_after=1):
    """the start, the recorded lap twice, then the lap with one stretch driven at half speed."""
    rows, meta = recording(folder)
    before, lap = flying_lap(rows, meta)
    lap_ms = round(sum(meta["sector_times"]) * 1000)
    slow = slowed(lap, slow_from, slow_to)
    slow_ms = lap_ms + round((slow_to - slow_from) * 1000 / 60)
    script = [(row, 0, -1) for row in before] + [(row, 1, -1) for row in lap] \
        + [(row, 2, lap_ms) for row in lap] + [(row, 3, lap_ms) for row in slow] \
        + [(row, 4, slow_ms) for row in lap[:laps_after]]
    return [datagram(row, 5000 + n, count, last) for n, (row, count, last) in enumerate(script)], \
        len(before), len(lap), meta, lap_ms


def test_the_tracker_keeps_every_laps_trace_and_reads_the_delta_live(tmp_path):
    sent, lead, lap, meta, lap_ms = race("lake_louise_short_track", 1500, 1800)
    time = FakeTime()
    store, session = tracker(tmp_path, time)

    # nothing to compare with until a lap that counts has been driven: lap 1 is the start
    send(session, time, sent[:lead + 2 * lap])
    assert session.delta() is None and session.behind_ms() is None
    send(session, time, sent[lead + 2 * lap:lead + 2 * lap + 1])
    reference = session.delta()["reference"]
    assert (reference["lap"], reference["ms"]) == (2, lap_ms)

    # lap 3, level until the slow stretch
    at = lead + 2 * lap + 1
    send(session, time, sent[at:at + 1400])
    assert session.behind_ms() == pytest.approx(0, abs=20)
    # then three hundred packets lost through it, five seconds, and no more after
    send(session, time, sent[at + 1400:at + 2600])
    assert session.behind_ms() == pytest.approx(5000, abs=20)
    # no sector of this lap is finished yet
    assert session.delta()["sectors"] == []
    # past the end of the first sector, forty seconds in on the reference lap
    send(session, time, sent[at + 2600:at + 2900])
    assert session.delta()["sectors"] == [pytest.approx(5000, abs=20)]
    assert session.behind_ms() == pytest.approx(5000, abs=20)
    send(session, time, sent[at + 2900:])
    assert session.behind_ms() == pytest.approx(0, abs=20)

    # each lap seen whole has its trace, every packet of it
    stored = store.laps(session.session_id)
    traced = store.traced_laps(session.session_id)
    assert [traced[l.id] for l in stored] == [(lap, 0), (lap, 0), (lap + 300, 0)]
    trace = store.lap_trace(stored[1].id)
    assert trace.ticks == tuple(range(lap))
    assert (trace.x[0], trace.gear[0]) == (decode_first(sent[lead + lap]), 0)

    # the lap just finished, sector by sector: the time went in the first and nowhere else
    last = session.delta()["last"]
    assert (last["lap"], last["is_reference"], last["ms"]) == (3, False, 5000)
    assert last["sectors"] == [pytest.approx(5000, abs=20), pytest.approx(0, abs=20)]
    assert sum(last["sectors"]) == 5000


def decode_first(sent):
    from gt7endurance.telemetry import crypto
    return decode(crypto.decrypt(sent)[1]).position[0]


def test_a_faster_lap_takes_over_as_the_reference_and_an_excluded_one_gives_it_back(tmp_path):
    rows, meta = recording("northern_isle_speedway")
    before, lap = flying_lap(rows, meta)
    lap_ms = round(sum(meta["sector_times"]) * 1000)
    slow = slowed(lap, 200, 320)
    slow_ms = lap_ms + 2000
    script = [(row, 0, -1) for row in before] + [(row, 1, -1) for row in lap] \
        + [(row, 2, lap_ms) for row in slow] + [(row, 3, slow_ms) for row in lap] \
        + [(row, 4, lap_ms) for row in lap[:400]]
    time = FakeTime()
    store, session = tracker(tmp_path, time)
    send(session, time, [datagram(row, 5000 + n, count, last)
                         for n, (row, count, last) in enumerate(script)])

    # lap 2 was the reference while lap 3 was driven, and lap 3 beat it by two seconds
    delta = session.delta()
    assert (delta["reference"]["lap"], delta["reference"]["ms"]) == (3, lap_ms)
    assert (delta["last"]["lap"], delta["last"]["is_reference"], delta["last"]["ms"]) == (3, True, 0)
    assert session.behind_ms() == pytest.approx(0, abs=20)

    # the fast lap is struck out by hand: the slower one is what is left to compare with
    fast = store.laps(session.session_id)[2]
    store.set_lap_excluded(fast.id, True, "test")
    delta = session.delta()
    assert (delta["reference"]["lap"], delta["reference"]["ms"]) == (2, slow_ms)
    assert delta["last"]["ms"] == -2000 and delta["last"]["is_reference"] is False

    # and after a restart the reference is read back from storage
    again = SessionTracker.resume(store, session.session_id, time.mono_ns, time.wall_ms)
    assert again.delta()["reference"]["lap"] == 2
    store.set_lap_excluded(fast.id, False, "test")
    assert again.delta()["reference"]["lap"] == 3


def test_a_database_from_before_traces_gains_the_table(tmp_path):
    path = tmp_path / "old.db"
    Store(path).close()
    raw = sqlite3.connect(path)
    raw.executescript("alter table tyre_sets drop column assumed; alter table sessions drop column fuel_capacity; alter table laps drop column off_road_ms; alter table laps drop column off_road_allowed; drop table lap_traces; alter table laps drop column position; alter table laps drop column cars; drop table conditions;"
                      " alter table sessions drop column race_laps;"
                      " alter table sessions drop column mode;"
                      " alter table sessions drop column expected_fuel_per_lap;"
                      " pragma user_version = 9;")
    raw.close()
    store = Store(path)
    assert store.traced_laps(1) == {} and store.lap_trace(1) is None


def test_the_live_delta_is_sent_between_states_only_when_it_moves(tmp_path, monkeypatch):
    from gt7endurance.tools import serve

    class Session:
        behind = None
        place = None

        def behind_ms(self):
            return self.behind

        def beside(self):
            return self.place

    async def scenario():
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(serve, "LIVE_INTERVAL_S", 0.01)
        said = []
        server = serve.Server(tmp_path, send=said.append)
        server.session, server.receiver = Session(), object()
        pulse = asyncio.create_task(server.pulse())
        for value in (None, 120, 120, 120, -40, None):
            server.session.behind = value
            await asyncio.sleep(0.05)
        # the lap to beat at the car's place goes with it, and is sent when that moves too
        for place in ({"at_m": 10.0}, {"at_m": 10.0}, {"at_m": 16.0}, None):
            server.session.place = place
            await asyncio.sleep(0.05)
        pulse.cancel()
        return [(m["behind_ms"], m["beside"]) for m in said if m["type"] == "live"]

    assert asyncio.run(scenario()) == [(120, None), (-40, None), (None, None), (None, {"at_m": 10.0}),
                                       (None, {"at_m": 16.0}), (None, None)]


def test_there_is_no_delta_in_the_pit_lane(tmp_path):
    sent, lead, lap, _, _ = race("northern_isle_speedway", 100, 110)
    time = FakeTime()
    _, session = tracker(tmp_path, time)
    send(session, time, sent[:lead + 2 * lap + 300])
    assert session.behind_ms() is not None
    # the pit lane is close enough to the track to be taken for it
    class InTheLane:
        in_pit = True

        def process(self, *seen):
            return None

    session._lane = InTheLane()
    send(session, time, sent[lead + 2 * lap + 300:lead + 2 * lap + 301])
    assert session.behind_ms() is None


def test_a_trace_keeps_fuel_tyres_and_steering_and_one_from_before_is_still_read():
    from gt7endurance.telemetry.protocol import KIND_C
    recorder = TraceRecorder()
    recorder.lap_started(200)
    for n in range(3):
        recorder.add(decode(build_plain(
            KIND_C, packet_id=200 + n, position=(1.0 * n, 2.0, 3.0), fuel_level=61.5 - 0.01 * n,
            tyre_temps=(70.25 + n, 71.5, 80.125, 81.0 - n), steering=-0.4 + 0.3 * n)))
    trace = recorder.take()
    single = lambda value: decode(build_plain(fuel_level=value)).fuel_level
    assert trace.fuel == tuple(single(61.5 - 0.01 * n) for n in range(3))
    assert trace.tyres == ((70.25, 71.25, 72.25), (71.5,) * 3, (80.125,) * 3, (81.0, 80.0, 79.0))
    assert trace.steering == tuple(single(-0.4 + 0.3 * n) for n in range(3))
    assert LapTrace.decode(trace.encode()) == trace

    # as it was kept before: nine columns, and it reads back with none of the rest
    before = LapTrace(*(getattr(trace, name) for name in
                        ("ticks", "x", "y", "z", "speed", "rpm", "throttle", "brake", "gear")))
    packed = before.encode()
    assert packed[4] == 1 and trace.encode()[4] == 2
    read = LapTrace.decode(packed)
    assert read == before and (read.fuel, read.tyres, read.steering) == (None, None, None)
    assert before.with_later(fuel=trace.fuel, tyres=trace.tyres, steering=trace.steering) == trace

    # the short packet has no steering in it, and a lap with one such packet keeps none
    assert decode(build_plain(KIND_C, steering=0.25)).steering_rad == 0.25
    assert decode(build_plain(position=(0.0, 0.0, 0.0))).steering_rad is None
    recorder.lap_started(300)
    recorder.add(decode(build_plain(KIND_C, packet_id=300, steering=0.1)))
    recorder.add(decode(build_plain(packet_id=301)))
    mixed = recorder.take()
    assert mixed.steering is None and mixed.fuel is not None
    assert LapTrace.decode(mixed.encode()) == mixed


def test_laps_kept_before_are_given_the_rest_from_their_recording(tmp_path):
    from gt7endurance.telemetry.capture import CaptureWriter
    from gt7endurance.tools import serve
    from gt7endurance.tracking import refill
    from gt7endurance.storage.store import SessionConfig

    sent, lead, lap, meta, lap_ms = race("lake_louise_short_track", 1500, 1800)
    time, said = FakeTime(), []
    server = serve.Server(tmp_path, send=said.append, mono_ns=time.mono_ns, wall_ms=time.wall_ms)
    store = server.store
    session = SessionTracker.create(store, SessionConfig(duration_ms=3_600_000), time.mono_ns, time.wall_ms)
    send(session, time, sent)
    laps = store.laps(session.session_id)
    kept = {one.id: store.lap_trace(one.id) for one in laps}
    assert all(trace.fuel and trace.tyres and trace.steering is None for trace in kept.values())

    # the same laps as a tracker before 2026-12-05 stored them, and the recording beside them
    raw = sqlite3.connect(server.database)
    for lap_id, trace in kept.items():
        first = LapTrace(*(getattr(trace, name) for name in
                           ("ticks", "x", "y", "z", "speed", "rpm", "throttle", "brake", "gear")))
        raw.execute("update lap_traces set data = ? where lap_id = ?", (first.encode(), lap_id))
    raw.commit()
    raw.close()
    assert store.lap_trace(laps[0].id).fuel is None
    server.captures.mkdir(parents=True, exist_ok=True)
    writer = CaptureWriter(server.captures / f"session-{session.session_id}-20261204-190557.gt7cap")
    for n, datagram in enumerate(sent):
        writer.write(datagram, n)
    writer.close()

    assert set(store.first_traces(session.session_id)) == set(kept)
    assert asyncio.run(server.fill_in_traces()) == len(laps)
    assert {lap_id: store.lap_trace(lap_id) for lap_id in kept} == kept
    assert store.first_traces(session.session_id) == {}
    noted = store.last_event(session.session_id, "traces_filled_in").payload
    assert noted["laps"] == len(laps) and noted["from"] == writer.path.name
    # a recording is gone through once
    assert refill.done(server.captures) == {writer.path.name: writer.path.stat().st_size}
    assert asyncio.run(server.fill_in_traces()) == 0

    # the page is sent what a lap has, and nothing for what it has not
    asyncio.run(server.cmd_trace({"lap_id": laps[1].id}))
    columns = said[-1]["columns"]
    assert set(columns) == {"ticks", "x", "y", "z", "speed", "rpm", "throttle", "brake", "gear",
                            "fuel", "tyre_fl", "tyre_fr", "tyre_rl", "tyre_rr"}
    assert columns["fuel"] == list(kept[laps[1].id].fuel)
    asyncio.run(server.cmd_trace({"lap_id": laps[1].id, "columns": ["ticks", "steering", "fuel"]}))
    assert set(said[-1]["columns"]) == {"ticks", "fuel"}


def test_a_lap_the_recording_does_not_hold_whole_is_left_as_it_was(tmp_path):
    from gt7endurance.telemetry import crypto
    from gt7endurance.telemetry.capture import CaptureWriter
    from gt7endurance.tracking import refill

    trace = circle_trace(packets=200)
    plain = [build_plain(packet_id=900 + n, position=(trace.x[n], 0.0, trace.z[n]), speed_mps=50.0,
                         fuel_level=40.0) for n in range(200)]

    def recorded(name, packets):
        writer = CaptureWriter(tmp_path / name)
        for n, one in enumerate(packets):
            writer.write(crypto.encrypt(one, 0x1000 + n), n)
        writer.close()
        return dict(refill.from_recording(writer.path, {7: trace.encode()}))

    whole = recorded("session-1-a.gt7cap", plain)
    assert set(whole) == {7} and whole[7].fuel == (40.0,) * 200 and whole[7].steering is None
    # a trace whose first packet is not the one the lap began on is found all the same
    late = LapTrace(*(getattr(trace, name)[1:] for name in
                      ("ticks", "x", "y", "z", "speed", "rpm", "throttle", "brake", "gear")))
    writer = tmp_path / "session-1-a.gt7cap"
    assert dict(refill.from_recording(writer, {8: late.encode()}))[8].fuel == (40.0,) * 199
    # one packet of the lap is not in the recording
    assert recorded("session-1-b.gt7cap", plain[:120] + plain[121:]) == {}
    # one packet is there with the car somewhere else
    moved = build_plain(packet_id=1020, position=(trace.x[120] + 0.5, 0.0, trace.z[120]), speed_mps=50.0)
    assert recorded("session-1-c.gt7cap", plain[:120] + [moved] + plain[121:]) == {}
    assert refill.recordings(tmp_path)[0][0] == 1 and len(refill.recordings(tmp_path)) == 3
    assert dict(refill.from_recording(tmp_path / "not-there.gt7cap", {7: trace.encode()})) == {}


def test_the_driver_can_say_which_lap_is_the_one_to_beat(tmp_path):
    sent, lead, lap, meta, lap_ms = race("lake_louise_short_track", 1500, 1800)
    time, said = FakeTime(), []
    store, session = tracker(tmp_path, time)
    session.on_change = said.append
    send(session, time, sent)
    laps = store.laps(session.session_id)
    # left alone, the fastest lap that counts is the one to beat
    reference = session.delta()["reference"]
    assert (reference["lap"], reference["chosen"]) == (2, False)

    # the slower lap is chosen: it is the one to beat from then on, and the session says so
    session.set_reference(laps[2].id)
    reference = session.delta()["reference"]
    assert (reference["lap"], reference["ms"], reference["chosen"]) == (3, lap_ms + 5000, True)
    assert reference["session"] is None and said[-1] == f"the lap to beat is now lap 3 of session {session.session_id}"
    assert store.last_event(session.session_id, "reference_chosen").payload["lap_id"] == laps[2].id
    # a quicker lap driven afterwards does not take it over
    send(session, time, sent[lead + lap:lead + 2 * lap + 1])
    assert session.delta()["reference"]["lap"] == 3

    # it is kept across the app being closed and opened again
    again = SessionTracker.resume(store, session.session_id, time.mono_ns, time.wall_ms)
    assert again.delta()["reference"]["lap"] == 3 and again.delta()["reference"]["chosen"]
    # and given up when the driver says: the fastest lap is the one to beat again
    again.set_reference(None)
    reference = again.delta()["reference"]
    assert (reference["lap"], reference["chosen"]) == (2, False)
    assert store.last_event(session.session_id, "reference_chosen").payload["lap_id"] is None
    assert not SessionTracker.resume(store, session.session_id, time.mono_ns, time.wall_ms).reference_chosen

    # a lap there is not, or one with no trace, cannot be chosen
    with pytest.raises(ValueError):
        again.set_reference(99_999)
    assert again.delta()["reference"]["lap"] == 2


def test_a_lap_chosen_from_another_session_is_followed_and_one_from_another_road_is_dropped(tmp_path):
    here, lead, lap, meta, lap_ms = race("lake_louise_short_track", 1500, 1800)
    time = FakeTime()
    store, first = tracker(tmp_path, time)
    send(first, time, here)
    first.end()
    quick = store.laps(first.session_id)[1]

    # the same road, another session: the lap from before is the one to beat from lap 1
    said = []
    second = SessionTracker.create(store, SessionConfig(duration_ms=3_600_000), time.mono_ns, time.wall_ms)
    second.on_change = said.append
    second.set_reference(quick.id)
    send(second, time, here)
    reference = second.delta()["reference"]
    assert (reference["lap_id"], reference["session"], reference["chosen"]) == (quick.id, first.session_id, True)
    assert store.last_event(second.session_id, "reference_dropped") is None
    second.end()

    # another track: once a lap here shows the road is not the same, the choice is let go
    elsewhere = race("trial_mountain_circuit", 1500, 1800)[0]
    third = SessionTracker.create(store, SessionConfig(duration_ms=3_600_000), time.mono_ns, time.wall_ms)
    third.on_change = said.append
    third.set_reference(quick.id)
    send(third, time, elsewhere)
    reference = third.delta()["reference"]
    assert reference["chosen"] is False and reference["session"] is None
    dropped = store.last_event(third.session_id, "reference_dropped").payload
    assert (dropped["lap_id"], dropped["chosen"]) == (quick.id, True)
    assert "not driven on this road" in said[-1]
    assert store.last_event(third.session_id, "reference_chosen").payload["lap_id"] is None
