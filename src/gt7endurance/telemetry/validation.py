"""sanity checks on a decoded packet.

a packet with any issue is counted and never applied to telemetry state. the
checks are limited to conditions that cannot be legitimate telemetry in the
fields that sequencing and lap tracking depend on, so that an unverified
assumption about a secondary field can never block lap data.
"""

import math

from .packet import TelemetryPacket


def validate(packet: TelemetryPacket) -> tuple[str, ...]:
    issues = []

    if packet.packet_id < 0:
        issues.append(f"packet_id negative: {packet.packet_id}")
    if packet.lap_count < -1:
        issues.append(f"lap_count below -1: {packet.lap_count}")

    for name in ("best_lap_ms", "last_lap_ms"):
        value = getattr(packet, name)
        if value is not None and value < 0:
            issues.append(f"{name} negative: {value}")

    for name in ("fuel_level", "fuel_capacity", "speed_mps"):
        value = getattr(packet, name)
        if not math.isfinite(value):
            issues.append(f"{name} not finite: {value}")

    return tuple(issues)
