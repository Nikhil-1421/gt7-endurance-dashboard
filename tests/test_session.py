from pathlib import Path

import pytest

from builders import FakeTime, build_datagram, build_sample
from gt7endurance.storage.store import SessionConfig, Store
from gt7endurance.telemetry.capture import CaptureReader
from gt7endurance.telemetry.pipeline import TelemetryPipeline
from gt7endurance.tracking.clock import ENDED, RUNNING
from gt7endurance.tracking.session import SessionTracker

CAPTURE = Path(__file__).parent / "fixtures" / "captures" / "ps5-20261127-154926.gt7cap"
CONFIG = SessionConfig(track="lobby", car="car 3531", duration_ms=8 * 3_600_000)
TICK_NS = 1_001_000_000 // 60

# from the capture: (lap, time, kind, ms from the first packet to the lap event)
CAPTURE_LAPS = [(1, 83_900, "start", 90_491), (2, 91_000, "normal", 181_498)]


@pytest.fixture(scope="module")
def capture():
    return list(CaptureReader(CAPTURE))


def lap_rows(store, session_id):
    return [(l.run, l.lap_number, l.duration_ms, l.kind, l.source) for l in store.laps(session_id)]


def new_session(tmp_path, time, name="sessions.db"):
    store = Store(tmp_path / name, wall_ms=time.wall_ms)
    return store, SessionTracker.create(store, CONFIG, time.mono_ns, time.wall_ms)


def test_capture_replay_records_the_laps_the_game_reported(tmp_path, capture):
    time = FakeTime(mono_ns=capture[0][0])
    store, session = new_session(tmp_path, time)
    recorded = []
    session.on_lap = recorded.append
    session.start()
    pipeline = TelemetryPipeline(on_sample=session.on_sample)

    for received_ns, datagram in capture:
        pipeline.feed(datagram, received_ns)

    laps = store.laps(session.session_id)
    assert [(l.lap_number, l.duration_ms, l.kind) for l in laps] == [
        (number, duration, kind) for number, duration, kind, _ in CAPTURE_LAPS
    ]
    assert [l.completed_elapsed_ms for l in laps] == [at for *_, at in CAPTURE_LAPS]
    assert all(l.source == "telemetry" and l.boundary_observed and l.run == 1 for l in laps)
    assert [e.lap_number for e in recorded] == [1, 2]
    assert laps[1].completed_elapsed_ms - laps[0].completed_elapsed_ms == pytest.approx(
        laps[1].duration_ms, abs=17)
    types = [e.type for e in store.events(session.session_id)]
    assert types == ["session_created", "session_started", "lap_recorded", "lap_recorded"]
    assert store.session(session.session_id).tracker.lap_count == 3


def test_repeated_recent_packets_add_nothing(tmp_path, capture):
    time = FakeTime(mono_ns=capture[0][0])
    store, session = new_session(tmp_path, time)
    session.start()
    pipeline = TelemetryPipeline(on_sample=session.on_sample)

    # every packet arrives twice, and the 500 packets around each lap event a third time
    for index, (received_ns, datagram) in enumerate(capture):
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


def test_two_replays_into_fresh_databases_give_identical_records(tmp_path, capture):
    results = []
    for name in ("a.db", "b.db"):
        time = FakeTime(mono_ns=capture[0][0])
        store, session = new_session(tmp_path, time, name)
        session.start()
        pipeline = TelemetryPipeline(on_sample=session.on_sample)
        for received_ns, datagram in capture:
            pipeline.feed(datagram, received_ns)
        results.append((store.laps(session.session_id), store.events(session.session_id)))
    assert results[0] == results[1]


@pytest.mark.parametrize("split", [1, 200, 395, 396, 3000, 5423, 5424, 5425, 8000, 10879, 10880])
def test_restart_at_any_point_loses_and_duplicates_nothing(tmp_path, capture, split):
    t0 = capture[0][0]
    time = FakeTime(mono_ns=t0)
    store, session = new_session(tmp_path, time)
    session_id = session.session_id
    session.start()
    pipeline = TelemetryPipeline(on_sample=session.on_sample)
    for received_ns, datagram in capture[:split]:
        pipeline.feed(datagram, received_ns)
    store.close()

    # a new process: fresh pipeline, unrelated monotonic clock, wall clock carried on
    shift = 123_456_789_000
    restart_ns = capture[split][0]
    later = FakeTime(mono_ns=restart_ns + shift, wall_ms=time.wall + (restart_ns - t0) // 1_000_000)
    store = Store(tmp_path / "sessions.db", wall_ms=later.wall_ms)
    resumed = SessionTracker.resume(store, store.running_session().id, later.mono_ns, later.wall_ms)
    pipeline = TelemetryPipeline(on_sample=resumed.on_sample)
    for received_ns, datagram in capture[split:]:
        pipeline.feed(datagram, received_ns + shift)

    assert resumed.clock.status == RUNNING and resumed.clock.recovered
    laps = store.laps(session_id)
    assert [(l.run, l.lap_number, l.duration_ms, l.kind, l.source) for l in laps] == [
        (1, number, duration, kind, "telemetry") for number, duration, kind, _ in CAPTURE_LAPS
    ]
    for lap, (*_, at) in zip(laps, CAPTURE_LAPS):
        if lap.boundary_observed:
            assert lap.completed_elapsed_ms == pytest.approx(at, abs=1)
        else:
            assert lap.completed_elapsed_ms is None
    # only a lap whose boundary was the first packet after the restart is unobserved
    assert [l.boundary_observed for l in laps] == [split != 5424, split != 10879]
    types = [e.type for e in store.events(session_id)]
    assert types.count("session_recovered") == 1
    assert types.count("lap_recorded") == 2
    assert "duplicate_lap_rejected" not in types


def test_laps_before_the_session_starts_are_not_recorded(tmp_path, capture):
    time = FakeTime(mono_ns=capture[0][0])
    store, session = new_session(tmp_path, time)
    pipeline = TelemetryPipeline(on_sample=session.on_sample)
    for received_ns, datagram in capture[:6000]:
        pipeline.feed(datagram, received_ns)
    assert store.laps(session.session_id) == []

    time.mono = capture[6000][0]
    session.start()
    for received_ns, datagram in capture[6000:]:
        pipeline.feed(datagram, received_ns)

    laps = store.laps(session.session_id)
    assert [(l.lap_number, l.duration_ms, l.kind) for l in laps] == [(2, 91_000, "normal")]
    assert laps[0].completed_elapsed_ms == (capture[10879][0] - capture[6000][0]) // 1_000_000


def test_ended_session_ignores_telemetry(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    session.start()
    session.on_sample(build_sample(100, 3, received_ns=time.mono))
    time.advance_ms(95_000)
    session.on_sample(build_sample(5_800, 4, last_lap=95_000, received_ns=time.mono))
    session.end()
    time.advance_ms(95_000)
    session.on_sample(build_sample(11_500, 5, last_lap=94_000, received_ns=time.mono))

    assert lap_rows(store, session.session_id) == [(1, 3, 95_000, "normal", "telemetry")]
    assert session.clock.status == ENDED
    assert store.running_session() is None
    assert store.session(session.session_id).clock.ended_elapsed_ms == 95_000


def test_clock_adjustment_is_persisted_and_audited(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    session.start()
    time.advance_ms(10_000)
    session.adjust_clock(-1_250)

    assert session.clock.elapsed_ms() == 8_750
    assert store.session(session.session_id).clock.adjust_ms == -1_250
    event = store.events(session.session_id)[-1]
    assert (event.type, event.payload, event.elapsed_ms) == (
        "clock_adjusted", {"delta_ms": -1_250}, 8_750)


def test_recovery_records_how_long_the_tracker_was_away(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    session.start()
    session.on_sample(build_sample(100, 3, received_ns=time.mono))
    store.close()

    later = FakeTime(mono_ns=42, wall_ms=time.wall + 75_000)
    store = Store(tmp_path / "sessions.db", wall_ms=later.wall_ms)
    resumed = SessionTracker.resume(store, session.session_id, later.mono_ns, later.wall_ms)

    assert resumed.clock.elapsed_ms() == 75_000
    event = store.events(session.session_id)[-1]
    assert event.type == "session_recovered"
    assert event.payload == {"not_seen_alive_for_ms": 75_000, "lap_count": 3, "run": 1}
    assert event.elapsed_ms == 75_000


def test_lap_finished_while_the_tracker_was_down_is_recorded_once(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    session.start()
    session.on_sample(build_sample(100, 3, received_ns=time.mono))
    store.close()

    later = FakeTime(mono_ns=42, wall_ms=time.wall + 300_000)
    store = Store(tmp_path / "sessions.db", wall_ms=later.wall_ms)
    resumed = SessionTracker.resume(store, session.session_id, later.mono_ns, later.wall_ms)
    for packet_id in (18_000, 18_001, 18_002):
        resumed.on_sample(build_sample(packet_id, 6, last_lap=92_000, received_ns=later.mono))

    assert lap_rows(store, session.session_id) == [
        (1, 3, None, "normal", "missing"), (1, 4, None, "normal", "missing"),
        (1, 5, 92_000, "normal", "telemetry"),
    ]
    assert all(l.completed_elapsed_ms is None for l in store.laps(session.session_id))


def test_game_session_restart_continues_in_a_new_run(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    session.start()
    steps = [(4, 90_000), (5, 91_000), (0, None), (1, None), (2, 84_000), (3, 90_800)]
    for offset, (lap_count, last_lap) in enumerate(steps):
        time.advance_ms(90_000)
        session.on_sample(build_sample(1000 + offset, lap_count, last_lap, received_ns=time.mono))

    assert lap_rows(store, session.session_id) == [
        (1, 4, 91_000, "normal", "telemetry"),
        (2, 1, 84_000, "start", "telemetry"),
        (2, 2, 90_800, "normal", "telemetry"),
    ]
    events = [e for e in store.events(session.session_id) if e.type == "game_session_restarted"]
    assert [e.payload["run"] for e in events] == [2]
    assert store.session(session.session_id).tracker.run == 2


def test_telemetry_interruptions_are_logged(tmp_path):
    time = FakeTime()
    store, session = new_session(tmp_path, time)
    session.start()
    pipeline = TelemetryPipeline(on_sample=session.on_sample)

    def feed(packet_id, lap_count=3):
        pipeline.feed(build_datagram(packet_id=packet_id, lap_count=lap_count), time.mono)

    feed(1000)
    time.advance_ms(17)
    feed(1001)
    time.advance_ms(10_000)
    feed(1600)                       # 598 packets never arrived
    time.advance_ms(4_000)
    feed(1601)                       # silence with no ids missing
    time.advance_ms(60_000)
    feed(7)                          # the game was restarted

    events = [(e.type, e.payload) for e in store.events(session.session_id)][2:]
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
