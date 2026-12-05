"""build synthetic gt7 packets for tests.

the offsets here are transcribed by hand from docs/telemetry-protocol.md and
deliberately do not reuse the decoder's layout: a wrong offset on either side
makes the tests disagree.
"""

import struct

from gt7endurance.telemetry import crypto
from gt7endurance.telemetry.protocol import KIND_A, MAGIC, PacketKind

OFFSETS = {
    "position": (0x04, "3f"),
    "velocity": (0x10, "3f"),
    "rotation": (0x1C, "3f"),
    "orientation_to_north": (0x28, "f"),
    "angular_velocity": (0x2C, "3f"),
    "body_height": (0x38, "f"),
    "engine_rpm": (0x3C, "f"),
    "fuel_level": (0x44, "f"),
    "fuel_capacity": (0x48, "f"),
    "speed_mps": (0x4C, "f"),
    "boost": (0x50, "f"),
    "oil_pressure": (0x54, "f"),
    "water_temp": (0x58, "f"),
    "oil_temp": (0x5C, "f"),
    "tyre_temps": (0x60, "4f"),
    "packet_id": (0x70, "i"),
    "lap_count": (0x74, "h"),
    "total_laps": (0x76, "h"),
    "best_lap_raw": (0x78, "i"),
    "last_lap_raw": (0x7C, "i"),
    "day_progression_ms": (0x80, "i"),
    "pre_race_position": (0x84, "h"),
    "pre_race_car_count": (0x86, "h"),
    "min_alert_rpm": (0x88, "h"),
    "max_alert_rpm": (0x8A, "h"),
    "calculated_max_speed": (0x8C, "h"),
    "flags": (0x8E, "H"),
    "gears": (0x90, "B"),
    "throttle": (0x91, "B"),
    "brake": (0x92, "B"),
    "road_plane": (0x94, "3f"),
    "road_plane_distance": (0xA0, "f"),
    "wheel_rps": (0xA4, "4f"),
    "tyre_radius": (0xB4, "4f"),
    "suspension_height": (0xC4, "4f"),
    "clutch": (0xF4, "f"),
    "clutch_engagement": (0xF8, "f"),
    "rpm_after_clutch": (0xFC, "f"),
    "transmission_top_speed": (0x100, "f"),
    "gear_ratios": (0x104, "8f"),
    "car_code": (0x124, "i"),
}

# past the base packet, in kind c only
TAIL_OFFSETS = {
    "steering": (0x128, "f"),
    "lap_clock_raw": (0x15C, "i"),
}

DEFAULTS = {
    "packet_id": 1,
    "lap_count": 1,
    "best_lap_raw": -1,
    "last_lap_raw": -1,
    "fuel_level": 50.0,
    "fuel_capacity": 100.0,
    "flags": 1,
}


def build_plain(kind: PacketKind = KIND_A, **values) -> bytes:
    buffer = bytearray(kind.size)
    struct.pack_into("<i", buffer, 0, MAGIC)
    for name, value in {**DEFAULTS, **values}.items():
        offset, fmt = OFFSETS[name] if name in OFFSETS else TAIL_OFFSETS[name]
        if len(fmt) > 1:
            struct.pack_into("<" + fmt, buffer, offset, *value)
        else:
            struct.pack_into("<" + fmt, buffer, offset, value)
    return bytes(buffer)


def build_datagram(kind: PacketKind = KIND_A, iv_seed: int = 0x12345678, **values) -> bytes:
    return crypto.encrypt(build_plain(kind, **values), iv_seed)


TICK_NS = 1_001_000_000 // 60


def build_sample(packet_id, lap_count, last_lap=None, missed=0, restarted=False, fuel=50.0,
                 received_ns=None):
    from gt7endurance.telemetry.packet import decode
    from gt7endurance.telemetry.pipeline import TelemetrySample

    packet = decode(build_plain(
        packet_id=packet_id, lap_count=lap_count, fuel_level=fuel,
        last_lap_raw=-1 if last_lap is None else last_lap,
    ))
    when = packet_id * TICK_NS if received_ns is None else received_ns
    return TelemetrySample(packet, when, missed, restarted)


class FakeTime:
    """hand-driven monotonic and wall clocks that advance together unless told otherwise."""

    def __init__(self, mono_ns=5_000_000_000, wall_ms=1_800_000_000_000):
        self.mono = mono_ns
        self.wall = wall_ms

    def mono_ns(self):
        return self.mono

    def wall_ms(self):
        return self.wall

    def advance_ms(self, ms):
        self.mono += ms * 1_000_000
        self.wall += ms

    def follow(self, mono_ns):
        """move both clocks forward to a monotonic timestamp, as a replay does."""
        self._carry_ns = getattr(self, "_carry_ns", 0) + mono_ns - self.mono
        whole_ms, self._carry_ns = divmod(self._carry_ns, 1_000_000)
        self.wall += whole_ms
        self.mono = mono_ns
