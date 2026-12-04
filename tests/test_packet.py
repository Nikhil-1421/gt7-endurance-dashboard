import json
import struct
from pathlib import Path

import pytest

from builders import OFFSETS, build_plain
from gt7endurance.telemetry import crypto
from gt7endurance.telemetry import packet as packet_module
from gt7endurance.telemetry.packet import PacketDecodeError, decode
from gt7endurance.telemetry.protocol import KIND_A, KIND_B, KIND_C, KIND_TILDE, MAGIC
from gt7endurance.telemetry.validation import validate

PARITY = json.loads(
    (Path(__file__).parent / "fixtures" / "race_engineer_parity_packets.json").read_text()
)

# a distinct, exactly representable value for every field
PROBES = {
    "position": (1.5, 2.5, 3.5),
    "velocity": (4.5, 5.5, 6.5),
    "rotation": (0.25, -0.5, 0.75),
    "orientation_to_north": 0.125,
    "angular_velocity": (-0.25, 0.5, -0.75),
    "body_height": 0.0625,
    "engine_rpm": 7250.0,
    "fuel_level": 37.25,
    "fuel_capacity": 100.0,
    "speed_mps": 64.5,
    "boost": 1.75,
    "oil_pressure": 5.5,
    "water_temp": 85.0,
    "oil_temp": 110.0,
    "tyre_temps": (71.5, 72.5, 73.5, 74.5),
    "packet_id": 987654,
    "lap_count": 42,
    "total_laps": 0,
    "best_lap_raw": 93211,
    "last_lap_raw": 93444,
    "day_progression_ms": 43_200_000,
    "pre_race_position": 3,
    "pre_race_car_count": 16,
    "min_alert_rpm": 7000,
    "max_alert_rpm": 8500,
    "calculated_max_speed": 312,
    "flags": 0b1010_0101_0011,
    "gears": 0x53,
    "throttle": 200,
    "brake": 17,
    "road_plane": (0.5, 0.25, -0.5),
    "road_plane_distance": -2.5,
    "wheel_rps": (10.5, 11.5, 12.5, 13.5),
    "tyre_radius": (0.3125, 0.3125, 0.34375, 0.34375),
    "suspension_height": (0.125, 0.25, 0.375, 0.5),
    "clutch": 0.25,
    "clutch_engagement": 0.75,
    "rpm_after_clutch": 7125.0,
    "transmission_top_speed": 2.5,
    "gear_ratios": (3.5, 2.25, 1.75, 1.375, 1.125, 0.9375, 0.8125, 0.6875),
    "car_code": 3298,
}

RENAMED = {"best_lap_raw": "best_lap_ms", "last_lap_raw": "last_lap_ms"}


def test_every_documented_field_has_a_probe():
    assert set(PROBES) == set(OFFSETS)


def test_documented_layout_covers_the_base_packet_without_overlap():
    used = bytearray(0x128)
    spans = [(0x00, 4), (0x40, 4), (0x93, 1), (0xD4, 32)]
    spans += [(offset, struct.calcsize("<" + fmt)) for offset, fmt in OFFSETS.values()]
    for offset, size in spans:
        assert not any(used[offset:offset + size]), f"overlap at 0x{offset:X}"
        used[offset:offset + size] = b"\x01" * size
    assert all(used)


@pytest.mark.parametrize("field", sorted(PROBES))
def test_field_is_read_from_its_documented_offset(field):
    offset, fmt = OFFSETS[field]
    value = PROBES[field]
    buffer = bytearray(0x128)
    struct.pack_into("<i", buffer, 0, MAGIC)
    if isinstance(value, tuple):
        struct.pack_into("<" + fmt, buffer, offset, *value)
    else:
        struct.pack_into("<" + fmt, buffer, offset, value)

    decoded = decode(bytes(buffer))

    if field == "gears":
        assert (decoded.current_gear, decoded.suggested_gear) == (3, 5)
    else:
        assert getattr(decoded, RENAMED.get(field, field)) == value


@pytest.mark.parametrize("case", PARITY["cases"])
def test_decodes_reference_packets_to_the_reference_values(case):
    expected = case["fields"]
    _, plain = crypto.decrypt(bytes.fromhex(case["cipher_hex"]))

    decoded = decode(plain)

    assert decoded.kind == "A"
    assert decoded.packet_id == expected["package_id"]
    assert decoded.lap_count == expected["current_lap"]
    assert decoded.total_laps == expected["total_laps"]
    assert decoded.best_lap_ms == (None if expected["best_lap_ms"] == -1 else expected["best_lap_ms"])
    assert decoded.last_lap_ms == (None if expected["last_lap_ms"] == -1 else expected["last_lap_ms"])
    assert decoded.fuel_level == expected["current_fuel"]
    assert decoded.fuel_capacity == expected["fuel_capacity"]
    assert decoded.speed_kmh == pytest.approx(expected["car_speed_kmh"], rel=1e-6)
    assert decoded.throttle / 2.55 == pytest.approx(expected["throttle"])
    assert decoded.brake / 2.55 == pytest.approx(expected["brake"])
    assert decoded.car_on_track is expected["in_race"]
    assert decoded.paused is expected["is_paused"]
    assert decoded.current_gear == expected["current_gear"]
    assert decoded.suggested_gear == expected["suggested_gear"]
    assert decoded.car_code == expected["car_id"]
    assert decoded.position == (
        expected["position_x"], expected["position_y"], expected["position_z"]
    )
    assert decoded.tyre_temps == (
        expected["tyre_temp_fl"], expected["tyre_temp_fr"],
        expected["tyre_temp_rl"], expected["tyre_temp_rr"],
    )
    assert decoded.pre_race_position == expected["current_position"]
    assert decoded.pre_race_car_count == expected["total_positions"]
    assert validate(decoded) == ()


def test_unset_lap_times_are_none_not_minus_one():
    decoded = decode(build_plain(best_lap_raw=-1, last_lap_raw=-1))
    assert decoded.best_lap_ms is None
    assert decoded.last_lap_ms is None


def test_lap_times_are_integer_milliseconds():
    decoded = decode(build_plain(best_lap_raw=94_979, last_lap_raw=95_234))
    assert (decoded.best_lap_ms, decoded.last_lap_ms) == (94_979, 95_234)
    assert isinstance(decoded.last_lap_ms, int)


def test_lap_count_is_signed():
    assert decode(build_plain(lap_count=-1)).lap_count == -1


@pytest.mark.parametrize(
    "bit, name",
    [(0, "FLAG_CAR_ON_TRACK"), (1, "FLAG_PAUSED"), (2, "FLAG_LOADING"), (3, "FLAG_IN_GEAR"),
     (4, "FLAG_HAS_TURBO"), (5, "FLAG_REV_LIMITER_ALERT"), (6, "FLAG_HANDBRAKE"),
     (7, "FLAG_LIGHTS"), (8, "FLAG_HIGH_BEAM"), (9, "FLAG_LOW_BEAM"), (10, "FLAG_ASM"),
     (11, "FLAG_TCS")],
)
def test_flag_bits(bit, name):
    assert getattr(packet_module, name) == 1 << bit
    decoded = decode(build_plain(flags=1 << bit))
    assert decoded.car_on_track is (bit == 0)
    assert decoded.paused is (bit == 1)
    assert decoded.loading is (bit == 2)


def test_speed_conversion():
    assert decode(build_plain(speed_mps=50.0)).speed_kmh == 180.0


@pytest.mark.parametrize("kind, extra", [(KIND_A, 0), (KIND_B, 20), (KIND_TILDE, 48), (KIND_C, 72)],
                         ids=["A", "B", "~", "C"])
def test_longer_packet_kinds_decode_the_base_and_keep_the_tail_raw(kind, extra):
    plain = bytearray(build_plain(kind, packet_id=5, lap_count=9, car_code=1234))
    plain[0x128:] = bytes(range(1, extra + 1))

    decoded = decode(bytes(plain))

    assert decoded.kind == kind.name
    assert (decoded.packet_id, decoded.lap_count, decoded.car_code) == (5, 9, 1234)
    assert decoded.extra == bytes(range(1, extra + 1))


@pytest.mark.parametrize("length", [0, 4, 295, 297, 367, 369])
def test_rejects_unsupported_plaintext_lengths(length):
    with pytest.raises(PacketDecodeError):
        decode(bytes(length))


def test_only_the_longest_packet_has_the_lap_clock():
    assert decode(build_plain(KIND_C, lap_clock_raw=41_500)).lap_clock_ms == 41_500
    # off a lap the game sends nothing useful there
    assert decode(build_plain(KIND_C, lap_clock_raw=-1)).lap_clock_ms is None
    assert decode(build_plain(KIND_C)).lap_clock_ms is None
    for kind in (KIND_A, KIND_B, KIND_TILDE):
        assert decode(build_plain(kind)).lap_clock_ms is None


def test_rejects_wrong_magic():
    plain = bytearray(build_plain())
    plain[0] ^= 0xFF
    with pytest.raises(PacketDecodeError):
        decode(bytes(plain))


def test_packet_is_immutable():
    decoded = decode(build_plain())
    with pytest.raises(AttributeError):
        decoded.lap_count = 99


@pytest.mark.parametrize(
    "values, fragment",
    [
        ({"packet_id": -5}, "packet_id"),
        ({"lap_count": -2}, "lap_count"),
        ({"best_lap_raw": -2}, "best_lap_ms"),
        ({"last_lap_raw": -1000}, "last_lap_ms"),
        ({"fuel_level": float("nan")}, "fuel_level"),
        ({"fuel_capacity": float("inf")}, "fuel_capacity"),
        ({"speed_mps": float("-inf")}, "speed_mps"),
    ],
)
def test_validation_flags_impossible_values(values, fragment):
    issues = validate(decode(build_plain(**values)))
    assert len(issues) == 1
    assert fragment in issues[0]


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"lap_count": -1},
        {"lap_count": 0, "flags": 0},
        {"fuel_level": 0.0, "fuel_capacity": 0.0},
        {"best_lap_raw": 0, "last_lap_raw": 0},
    ],
)
def test_validation_does_not_reject_values_that_may_be_legitimate(values):
    assert validate(decode(build_plain(**values))) == ()
