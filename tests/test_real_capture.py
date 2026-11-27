"""checks against a capture recorded from a ps5.

unlike the synthetic fixtures, these compare the decoder with the game. the
expected values are what the capture contains; see tests/fixtures/README.md
for how it was recorded.
"""

import math
from pathlib import Path

import pytest

from gt7endurance.telemetry.capture import CaptureReader
from gt7endurance.telemetry.pipeline import TelemetryPipeline

CAPTURE = Path(__file__).parent / "fixtures" / "captures" / "ps5-20261127-154926.gt7cap"
RECORDS = 11_227
FIRST_PACKET_ID = 801_411

# (packet id at which lap_count increased, new lap_count, last_lap_ms in that packet)
LAP_EVENTS = [(801_806, 1, None), (806_835, 2, 83_900), (812_290, 3, 91_000)]


@pytest.fixture(scope="module")
def replayed():
    samples = []
    pipeline = TelemetryPipeline(on_sample=samples.append)
    reader = CaptureReader(CAPTURE)
    lengths = set()
    for received_ns, datagram in reader:
        lengths.add(len(datagram))
        pipeline.feed(datagram, received_ns)
    return pipeline, samples, lengths, reader


def test_every_datagram_decrypts_decodes_and_validates(replayed):
    pipeline, samples, lengths, reader = replayed
    assert reader.truncated is False
    assert lengths == {296}
    assert pipeline.stats.as_dict() == {
        "datagrams": RECORDS, "accepted": RECORDS, "duplicates": 0, "out_of_order": 0,
        "missed": 0, "stream_restarts": 0, "unsupported_length": 0, "bad_magic": 0, "invalid": 0,
    }
    assert {s.packet.kind for s in samples} == {"A"}


def test_packet_ids_are_consecutive(replayed):
    _, samples, _, _ = replayed
    ids = [s.packet.packet_id for s in samples]
    assert ids == list(range(FIRST_PACKET_ID, FIRST_PACKET_ID + RECORDS))


def test_packets_arrive_at_60000_per_1001_seconds(replayed):
    _, samples, _, _ = replayed
    span_s = (samples[-1].received_ns - samples[0].received_ns) / 1e9
    assert (len(samples) - 1) / span_s == pytest.approx(60_000 / 1001, rel=1e-4)


def test_lap_time_arrives_in_the_packet_that_increments_the_lap_count(replayed):
    _, samples, _, _ = replayed
    events = [
        (now.packet.packet_id, now.packet.lap_count, now.packet.last_lap_ms)
        for before, now in zip(samples, samples[1:])
        if now.packet.lap_count != before.packet.lap_count
    ]
    assert events == LAP_EVENTS

    last_lap_changes = [
        now.packet.packet_id
        for before, now in zip(samples, samples[1:])
        if now.packet.last_lap_ms != before.packet.last_lap_ms
    ]
    assert last_lap_changes == [packet_id for packet_id, _, last in LAP_EVENTS if last is not None]


def test_reported_lap_times_match_elapsed_time_between_lap_events(replayed):
    _, samples, _, _ = replayed
    by_id = {s.packet.packet_id: s for s in samples}
    for (start_id, _, _), (end_id, _, lap_ms) in zip(LAP_EVENTS, LAP_EVENTS[1:]):
        arrival_ms = (by_id[end_id].received_ns - by_id[start_id].received_ns) / 1e6
        ticks_ms = (end_id - start_id) * 1001 / 60
        assert abs(arrival_ms - lap_ms) < 17
        assert abs(ticks_ms - lap_ms) < 17


def test_lap_count_starts_at_zero_and_lap_times_start_unset(replayed):
    _, samples, _, _ = replayed
    first = samples[0].packet
    assert (first.lap_count, first.last_lap_ms, first.best_lap_ms) == (0, None, None)
    assert {s.packet.total_laps for s in samples} == {0}


def test_documented_constants_hold(replayed):
    _, samples, _, _ = replayed
    assert {(s.packet.water_temp, s.packet.oil_temp) for s in samples} == {(85.0, 110.0)}
    assert {s.packet.fuel_capacity for s in samples} == {100.0}
    assert {s.packet.car_code for s in samples} == {3531}
    assert all(s.packet.car_on_track and not s.packet.paused and not s.packet.loading
               for s in samples)


def test_fuel_only_goes_down(replayed):
    _, samples, _, _ = replayed
    fuel = [s.packet.fuel_level for s in samples]
    assert all(later <= earlier for earlier, later in zip(fuel, fuel[1:]))
    assert 96.0 < fuel[-1] < fuel[0] < 100.0


def test_speed_field_agrees_with_the_velocity_vector(replayed):
    _, samples, _, _ = replayed
    for sample in samples[::50]:
        packet = sample.packet
        assert math.hypot(*packet.velocity) == pytest.approx(packet.speed_mps, rel=0.01, abs=0.1)


def test_gear_fields_are_plausible(replayed):
    _, samples, _, _ = replayed
    assert {s.packet.current_gear for s in samples} <= {1, 2, 3, 4, 5, 6}
    ratios = samples[0].packet.gear_ratios
    assert all(a > b > 0 for a, b in zip(ratios[:6], ratios[1:6]))
    assert ratios[6:] == (0.0, 0.0)
