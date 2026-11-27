from builders import build_plain
from gt7endurance.telemetry.packet import decode
from gt7endurance.telemetry.state import (
    REORDER_WINDOW_PACKETS,
    RESTART_SILENCE_NS,
    Sequencing,
    TelemetryState,
)

TICK_NS = 1_000_000_000 // 60


def packet(packet_id, **values):
    return decode(build_plain(packet_id=packet_id, **values))


def feed(state, ids, start_ns=0):
    return [state.ingest(packet(i), start_ns + n * TICK_NS) for n, i in enumerate(ids)]


def test_starts_empty():
    state = TelemetryState()
    assert state.latest is None
    assert state.latest_received_ns is None
    assert state.stats.as_dict() == dict.fromkeys(state.stats.as_dict(), 0)


def test_first_packet_is_accepted_whatever_its_id():
    state = TelemetryState()
    result = state.ingest(packet(500_000), 123)
    assert result.sequencing is Sequencing.ACCEPTED
    assert (result.missed, result.restarted) == (0, False)
    assert state.latest.packet_id == 500_000
    assert state.latest_received_ns == 123


def test_consecutive_packets_are_accepted_without_gaps():
    state = TelemetryState()
    results = feed(state, [10, 11, 12, 13])
    assert all(r.accepted and r.missed == 0 for r in results)
    assert state.stats.accepted == 4
    assert state.stats.missed == 0


def test_duplicate_is_dropped_and_state_is_untouched():
    state = TelemetryState()
    state.ingest(packet(10, lap_count=3), 100)
    result = state.ingest(packet(10, lap_count=4), 200)
    assert result.sequencing is Sequencing.DUPLICATE
    assert state.latest.lap_count == 3
    assert state.latest_received_ns == 100
    assert (state.stats.accepted, state.stats.duplicates) == (1, 1)


def test_late_packet_is_dropped_and_state_does_not_move_backwards():
    state = TelemetryState()
    feed(state, [10, 11, 12])
    result = state.ingest(packet(11, lap_count=7), 3 * TICK_NS)
    assert result.sequencing is Sequencing.OUT_OF_ORDER
    assert state.latest.packet_id == 12
    assert state.stats.out_of_order == 1


def test_gap_is_accepted_and_missing_packets_are_counted():
    state = TelemetryState()
    results = feed(state, [10, 14, 15, 20])
    assert [r.missed for r in results] == [0, 3, 0, 4]
    assert state.stats.missed == 7
    assert state.stats.accepted == 4


def test_reordered_pair_yields_one_accept_one_gap_and_one_drop():
    state = TelemetryState()
    results = feed(state, [10, 12, 11, 13])
    assert [r.sequencing for r in results] == [
        Sequencing.ACCEPTED, Sequencing.ACCEPTED, Sequencing.OUT_OF_ORDER, Sequencing.ACCEPTED,
    ]
    assert state.stats.missed == 1


def test_lower_id_after_silence_is_a_stream_restart():
    state = TelemetryState()
    state.ingest(packet(90_000), 0)
    result = state.ingest(packet(90_000 - 5), RESTART_SILENCE_NS)
    assert result.accepted and result.restarted
    assert state.latest.packet_id == 90_000 - 5
    assert state.stats.stream_restarts == 1


def test_lower_id_just_before_the_silence_threshold_is_only_late():
    state = TelemetryState()
    state.ingest(packet(90_000), 0)
    result = state.ingest(packet(90_000 - 5), RESTART_SILENCE_NS - 1)
    assert result.sequencing is Sequencing.OUT_OF_ORDER
    assert state.stats.stream_restarts == 0


def test_id_far_behind_is_a_stream_restart_even_without_silence():
    state = TelemetryState()
    state.ingest(packet(90_000), 0)
    late = state.ingest(packet(90_000 - REORDER_WINDOW_PACKETS), TICK_NS)
    restart = state.ingest(packet(90_000 - REORDER_WINDOW_PACKETS - 1), 2 * TICK_NS)
    assert late.sequencing is Sequencing.OUT_OF_ORDER
    assert restart.accepted and restart.restarted


def test_sustained_run_of_recent_lower_ids_is_never_accepted():
    state = TelemetryState()
    state.ingest(packet(300), 0)
    results = [state.ingest(packet(n), (n + 1) * TICK_NS) for n in range(100)]
    assert all(r.sequencing is Sequencing.OUT_OF_ORDER for r in results)
    assert state.latest.packet_id == 300
    assert state.stats.stream_restarts == 0


def test_replaying_a_whole_stream_never_accepts_a_packet_twice():
    state = TelemetryState()
    ids = list(range(100, 160))
    first = feed(state, ids)
    again = feed(state, ids, start_ns=len(ids) * TICK_NS)
    assert all(r.accepted for r in first)
    assert not any(r.accepted for r in again)
    assert state.stats.accepted == len(ids)
