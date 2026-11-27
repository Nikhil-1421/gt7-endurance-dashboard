import pytest

from builders import build_datagram
from gt7endurance.telemetry.capture import (
    HEADER,
    CaptureError,
    CaptureReader,
    CaptureWriter,
    replay,
)
from gt7endurance.telemetry.pipeline import TelemetryPipeline
from gt7endurance.telemetry.protocol import KIND_TILDE

TICK_NS = 1_000_000_000 // 60


def write_capture(path, records):
    with CaptureWriter(path) as writer:
        for received_ns, datagram in records:
            writer.write(datagram, received_ns)
    return path


def sample_records():
    return [
        (10 * TICK_NS, build_datagram(packet_id=10, lap_count=1)),
        (11 * TICK_NS, build_datagram(packet_id=11, lap_count=1)),
        (11 * TICK_NS + 5, build_datagram(packet_id=11, lap_count=1)),
        (12 * TICK_NS, b"not telemetry"),
        (14 * TICK_NS, build_datagram(KIND_TILDE, packet_id=14, lap_count=2, last_lap_raw=95_234)),
    ]


def test_round_trip_preserves_bytes_and_times(tmp_path):
    records = sample_records()
    path = write_capture(tmp_path / "session.gt7cap", records)

    reader = CaptureReader(path)

    assert list(reader) == records
    assert reader.truncated is False
    assert path.read_bytes().startswith(HEADER)


def test_empty_capture(tmp_path):
    path = write_capture(tmp_path / "empty.gt7cap", [])
    reader = CaptureReader(path)
    assert list(reader) == []
    assert reader.truncated is False


def test_writer_refuses_to_overwrite_a_capture(tmp_path):
    path = write_capture(tmp_path / "session.gt7cap", sample_records())
    with pytest.raises(FileExistsError):
        CaptureWriter(path)


def test_file_without_header_is_rejected(tmp_path):
    path = tmp_path / "other.bin"
    path.write_bytes(b"something else entirely")
    with pytest.raises(CaptureError):
        list(CaptureReader(path))


@pytest.mark.parametrize("cut", [1, 5, 11, 100])
def test_cut_off_final_record_is_reported_and_earlier_records_survive(tmp_path, cut):
    records = sample_records()[:2]
    path = write_capture(tmp_path / "session.gt7cap", records)
    path.write_bytes(path.read_bytes()[:-cut])

    reader = CaptureReader(path)

    assert list(reader) == records[:1]
    assert reader.truncated is True


def test_replay_gives_the_same_result_as_feeding_live(tmp_path):
    records = sample_records()
    path = write_capture(tmp_path / "session.gt7cap", records)

    live = TelemetryPipeline()
    for received_ns, datagram in records:
        live.feed(datagram, received_ns)

    replayed = TelemetryPipeline()
    reader = replay(path, replayed)

    assert reader.truncated is False
    assert replayed.stats.as_dict() == live.stats.as_dict()
    assert replayed.state.latest == live.state.latest
    assert replayed.state.latest_received_ns == live.state.latest_received_ns == 14 * TICK_NS
    assert replayed.stats.as_dict() == {
        "datagrams": 5, "accepted": 3, "duplicates": 1, "out_of_order": 0, "missed": 2,
        "stream_restarts": 0, "unsupported_length": 1, "bad_magic": 0, "invalid": 0,
    }


def test_replaying_twice_is_deterministic(tmp_path):
    path = write_capture(tmp_path / "session.gt7cap", sample_records())
    first, second = TelemetryPipeline(), TelemetryPipeline()
    replay(path, first)
    replay(path, second)
    assert first.stats.as_dict() == second.stats.as_dict()
    assert first.state.latest == second.state.latest
