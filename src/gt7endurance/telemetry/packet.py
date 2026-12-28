"""decode a decrypted gt7 telemetry packet.

offsets and types follow docs/telemetry-protocol.md. only the 0x128-byte base
packet is decoded; the extra tail of "B" and "~" packets is kept as raw bytes.
"""

import struct
from dataclasses import dataclass

from .protocol import BASE_SIZE, KIND_C, KINDS_BY_SIZE, LAP_CLOCK_OFFSET, MAGIC, STEERING_OFFSET, SURFACE_OFFSET

# (field, struct format) in wire order; None marks bytes that are skipped
_LAYOUT = (
    ("magic", "i"),                   # 0x00
    ("position", "3f"),               # 0x04
    ("velocity", "3f"),               # 0x10
    ("rotation", "3f"),               # 0x1c
    ("orientation_to_north", "f"),    # 0x28
    ("angular_velocity", "3f"),       # 0x2c
    ("body_height", "f"),             # 0x38
    ("engine_rpm", "f"),              # 0x3c
    (None, "4x"),                     # 0x40 iv seed
    ("fuel_level", "f"),              # 0x44
    ("fuel_capacity", "f"),           # 0x48
    ("speed_mps", "f"),               # 0x4c
    ("boost", "f"),                   # 0x50
    ("oil_pressure", "f"),            # 0x54
    ("water_temp", "f"),              # 0x58
    ("oil_temp", "f"),                # 0x5c
    ("tyre_temps", "4f"),             # 0x60
    ("packet_id", "i"),               # 0x70
    ("lap_count", "h"),               # 0x74
    ("total_laps", "h"),              # 0x76
    ("best_lap_raw", "i"),            # 0x78
    ("last_lap_raw", "i"),            # 0x7c
    ("day_progression_ms", "i"),      # 0x80
    ("pre_race_position", "h"),       # 0x84
    ("pre_race_car_count", "h"),      # 0x86
    ("min_alert_rpm", "h"),           # 0x88
    ("max_alert_rpm", "h"),           # 0x8a
    ("calculated_max_speed", "h"),    # 0x8c
    ("flags", "H"),                   # 0x8e
    ("gears", "B"),                   # 0x90
    ("throttle", "B"),                # 0x91
    ("brake", "B"),                   # 0x92
    (None, "x"),                      # 0x93 padding
    ("road_plane", "3f"),             # 0x94
    ("road_plane_distance", "f"),     # 0xa0
    ("wheel_rps", "4f"),              # 0xa4
    ("tyre_radius", "4f"),            # 0xb4
    ("suspension_height", "4f"),      # 0xc4
    (None, "32x"),                    # 0xd4 unknown
    ("clutch", "f"),                  # 0xf4
    ("clutch_engagement", "f"),       # 0xf8
    ("rpm_after_clutch", "f"),        # 0xfc
    ("transmission_top_speed", "f"),  # 0x100
    ("gear_ratios", "8f"),            # 0x104
    ("car_code", "i"),                # 0x124
)

_BASE = struct.Struct("<" + "".join(fmt for _, fmt in _LAYOUT))
assert _BASE.size == BASE_SIZE

FLAG_CAR_ON_TRACK = 1 << 0
FLAG_PAUSED = 1 << 1
FLAG_LOADING = 1 << 2
FLAG_IN_GEAR = 1 << 3
FLAG_HAS_TURBO = 1 << 4
FLAG_REV_LIMITER_ALERT = 1 << 5
FLAG_HANDBRAKE = 1 << 6
FLAG_LIGHTS = 1 << 7
FLAG_HIGH_BEAM = 1 << 8
FLAG_LOW_BEAM = 1 << 9
FLAG_ASM = 1 << 10
FLAG_TCS = 1 << 11

LAP_TIME_NOT_SET = -1


class PacketDecodeError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class TelemetryPacket:
    kind: str
    packet_id: int

    lap_count: int
    total_laps: int
    best_lap_ms: int | None
    last_lap_ms: int | None
    day_progression_ms: int
    pre_race_position: int
    pre_race_car_count: int

    flags: int
    fuel_level: float
    fuel_capacity: float
    speed_mps: float
    tyre_temps: tuple[float, float, float, float]
    car_code: int

    position: tuple[float, float, float]
    velocity: tuple[float, float, float]
    rotation: tuple[float, float, float]
    orientation_to_north: float
    angular_velocity: tuple[float, float, float]
    body_height: float
    engine_rpm: float
    boost: float
    oil_pressure: float
    water_temp: float
    oil_temp: float
    min_alert_rpm: int
    max_alert_rpm: int
    calculated_max_speed: int
    current_gear: int
    suggested_gear: int
    throttle: int
    brake: int
    road_plane: tuple[float, float, float]
    road_plane_distance: float
    wheel_rps: tuple[float, float, float, float]
    tyre_radius: tuple[float, float, float, float]
    suspension_height: tuple[float, float, float, float]
    clutch: float
    clutch_engagement: float
    rpm_after_clutch: float
    transmission_top_speed: float
    gear_ratios: tuple[float, ...]

    extra: bytes

    @property
    def car_on_track(self) -> bool:
        return bool(self.flags & FLAG_CAR_ON_TRACK)

    @property
    def paused(self) -> bool:
        return bool(self.flags & FLAG_PAUSED)

    @property
    def loading(self) -> bool:
        return bool(self.flags & FLAG_LOADING)

    @property
    def speed_kmh(self) -> float:
        return self.speed_mps * 3.6

    @property
    def has_lap_clock(self) -> bool:
        """whether this kind of packet carries the game's lap clock at all."""
        return len(self.extra) >= LAP_CLOCK_OFFSET - BASE_SIZE + 4

    @property
    def lap_clock_ms(self) -> int | None:
        """the game's clock for the lap in progress; None in the shorter packets, and off a lap."""
        at = LAP_CLOCK_OFFSET - BASE_SIZE
        if len(self.extra) < at + 4:
            return None
        clock = int.from_bytes(self.extra[at:at + 4], "little", signed=True)
        return clock if clock > 0 else None

    @property
    def surfaces(self) -> bytes | None:
        """what is under each wheel, a letter each; None in any packet but the long one."""
        if self.kind != KIND_C.name:
            return None
        at = SURFACE_OFFSET - BASE_SIZE
        return self.extra[at:at + 4]

    @property
    def steering_rad(self) -> float | None:
        """the steering wheel's angle as the game sends it; None in any packet but the long one."""
        if self.kind != KIND_C.name:
            return None
        return struct.unpack_from("<f", self.extra, STEERING_OFFSET - BASE_SIZE)[0]


def _unpack_base(plain: bytes) -> dict:
    values = iter(_BASE.unpack_from(plain, 0))
    fields = {}
    for name, fmt in _LAYOUT:
        if name is None:
            continue
        count = int(fmt[:-1]) if len(fmt) > 1 else 1
        fields[name] = next(values) if count == 1 else tuple(next(values) for _ in range(count))
    return fields


def _lap_time(raw: int) -> int | None:
    return None if raw == LAP_TIME_NOT_SET else raw


def decode(plain: bytes) -> TelemetryPacket:
    """decode decrypted packet bytes. raises PacketDecodeError on a bad length or magic."""
    kind = KINDS_BY_SIZE.get(len(plain))
    if kind is None:
        raise PacketDecodeError(f"unsupported packet length: {len(plain)}")

    fields = _unpack_base(plain)
    magic = fields.pop("magic")
    if magic != MAGIC:
        raise PacketDecodeError(f"bad magic: 0x{magic & 0xFFFFFFFF:08X}")

    gears = fields.pop("gears")
    return TelemetryPacket(
        kind=kind.name,
        best_lap_ms=_lap_time(fields.pop("best_lap_raw")),
        last_lap_ms=_lap_time(fields.pop("last_lap_raw")),
        current_gear=gears & 0x0F,
        suggested_gear=gears >> 4,
        extra=bytes(plain[BASE_SIZE:]),
        **fields,
    )
