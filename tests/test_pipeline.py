import json
from pathlib import Path

from builders import build_datagram
from gt7endurance.telemetry.monitor import (
    DISCONNECTED_AFTER_NS,
    STALE_AFTER_NS,
    LinkStatus,
    data_age_ns,
    link_status,
)
from gt7endurance.telemetry.pipeline import Outcome, TelemetryPipeline
from gt7endurance.telemetry.protocol import KIND_B, KIND_TILDE

PARITY = json.loads(
    (Path(__file__).parent / "fixtures" / "race_engineer_parity_packets.json").read_text()
)
TICK_NS = 1_000_000_000 // 60


def collecting_pipeline():
    samples = []
    return TelemetryPipeline(on_sample=samples.append), samples


def test_accepted_packet_updates_state_and_reaches_the_listener():
    pipeline, samples = collecting_pipeline()
    outcome = pipeline.feed(build_datagram(packet_id=10, lap_count=4, last_lap_raw=95_234), 1_000)

    assert outcome is Outcome.ACCEPTED
    assert pipeline.state.latest.lap_count == 4
    assert pipeline.state.latest_received_ns == 1_000
    assert len(samples) == 1
    assert samples[0].packet.last_lap_ms == 95_234
    assert samples[0].received_ns == 1_000
    assert (samples[0].missed_before, samples[0].stream_restarted) == (0, False)


def test_reference_ciphertext_flows_through_the_whole_pipeline():
    pipeline, samples = collecting_pipeline()
    case = PARITY["cases"][3]
    assert pipeline.feed(bytes.fromhex(case["cipher_hex"]), 0) is Outcome.ACCEPTED
    assert samples[0].packet.lap_count == case["fields"]["current_lap"] == 31
    assert samples[0].packet.last_lap_ms == case["fields"]["last_lap_ms"] == 93_444


def test_rejected_datagrams_are_counted_and_never_touch_state():
    pipeline, samples = collecting_pipeline()
    pipeline.feed(build_datagram(packet_id=10, lap_count=4), 0)

    assert pipeline.feed(b"", 1) is Outcome.UNSUPPORTED_LENGTH
    assert pipeline.feed(bytes(100), 2) is Outcome.UNSUPPORTED_LENGTH
    assert pipeline.feed(bytes(296), 3) is Outcome.BAD_MAGIC
    assert pipeline.feed(bytes.fromhex(PARITY["reject_hex"]), 4) is Outcome.BAD_MAGIC
    assert pipeline.feed(build_datagram(packet_id=11, lap_count=-7), 5) is Outcome.INVALID
    assert pipeline.feed(build_datagram(packet_id=12, fuel_level=float("nan")), 6) is Outcome.INVALID

    assert pipeline.state.latest.packet_id == 10
    assert pipeline.state.latest_received_ns == 0
    assert len(samples) == 1
    stats = pipeline.stats
    assert (stats.datagrams, stats.accepted) == (7, 1)
    assert (stats.unsupported_length, stats.bad_magic, stats.invalid) == (2, 2, 2)
    assert "fuel_level" in pipeline.last_invalid[0]


def test_invalid_packet_does_not_consume_its_packet_id():
    pipeline, samples = collecting_pipeline()
    pipeline.feed(build_datagram(packet_id=10), 0)
    pipeline.feed(build_datagram(packet_id=11, lap_count=-7), 1)
    assert pipeline.feed(build_datagram(packet_id=11, lap_count=2), 2) is Outcome.ACCEPTED
    assert [s.packet.packet_id for s in samples] == [10, 11]


def test_duplicates_and_late_packets_never_reach_the_listener():
    pipeline, samples = collecting_pipeline()
    outcomes = [
        pipeline.feed(build_datagram(packet_id=i), n * TICK_NS)
        for n, i in enumerate([10, 10, 11, 11, 13, 12, 13, 14])
    ]
    assert outcomes == [
        Outcome.ACCEPTED, Outcome.DUPLICATE, Outcome.ACCEPTED, Outcome.DUPLICATE,
        Outcome.ACCEPTED, Outcome.OUT_OF_ORDER, Outcome.DUPLICATE, Outcome.ACCEPTED,
    ]
    ids = [s.packet.packet_id for s in samples]
    assert ids == [10, 11, 13, 14]
    assert ids == sorted(set(ids))
    assert [s.missed_before for s in samples] == [0, 0, 1, 0]


def test_gap_and_restart_are_reported_on_the_sample():
    pipeline, samples = collecting_pipeline()
    pipeline.feed(build_datagram(packet_id=5000), 0)
    pipeline.feed(build_datagram(packet_id=5010), TICK_NS)
    pipeline.feed(build_datagram(packet_id=3), 10_000_000_000)
    assert [(s.missed_before, s.stream_restarted) for s in samples] == [
        (0, False), (9, False), (0, True),
    ]


def test_all_packet_kinds_are_accepted():
    pipeline, samples = collecting_pipeline()
    assert pipeline.feed(build_datagram(packet_id=1), 0) is Outcome.ACCEPTED
    assert pipeline.feed(build_datagram(KIND_B, packet_id=2), 1) is Outcome.ACCEPTED
    assert pipeline.feed(build_datagram(KIND_TILDE, packet_id=3), 2) is Outcome.ACCEPTED
    assert [s.packet.kind for s in samples] == ["A", "B", "~"]


def test_pipeline_works_without_a_listener():
    pipeline = TelemetryPipeline()
    assert pipeline.feed(build_datagram(), 0) is Outcome.ACCEPTED


def test_link_status_before_any_packet():
    assert link_status(None, 10**12) is LinkStatus.WAITING
    assert data_age_ns(None, 10**12) is None


def test_link_status_thresholds():
    last = 5_000_000_000
    assert link_status(last, last) is LinkStatus.CONNECTED
    assert link_status(last, last + STALE_AFTER_NS) is LinkStatus.CONNECTED
    assert link_status(last, last + STALE_AFTER_NS + 1) is LinkStatus.STALE
    assert link_status(last, last + DISCONNECTED_AFTER_NS) is LinkStatus.STALE
    assert link_status(last, last + DISCONNECTED_AFTER_NS + 1) is LinkStatus.DISCONNECTED
    assert data_age_ns(last, last + 42) == 42


def test_link_status_follows_an_interruption_and_recovery():
    pipeline = TelemetryPipeline()
    state = pipeline.state
    second = 1_000_000_000

    assert link_status(state.latest_received_ns, 0) is LinkStatus.WAITING
    pipeline.feed(build_datagram(packet_id=1, lap_count=5), 1 * second)
    assert link_status(state.latest_received_ns, 1 * second) is LinkStatus.CONNECTED
    assert link_status(state.latest_received_ns, 2 * second) is LinkStatus.STALE
    assert link_status(state.latest_received_ns, 60 * second) is LinkStatus.DISCONNECTED
    # the last known packet is kept, but its age says it is not live
    assert state.latest.lap_count == 5
    assert data_age_ns(state.latest_received_ns, 60 * second) == 59 * second

    pipeline.feed(build_datagram(packet_id=3541, lap_count=5), 60 * second)
    assert link_status(state.latest_received_ns, 60 * second) is LinkStatus.CONNECTED
    assert pipeline.stats.stream_restarts == 0
    assert pipeline.stats.missed == 3539
