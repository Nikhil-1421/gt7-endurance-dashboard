"""wire-level constants for the gt7 simulator interface.

every value here is documented with its sources in docs/telemetry-protocol.md.
"""

from dataclasses import dataclass

HEARTBEAT_PORT = 33739
TELEMETRY_PORT = 33740

KEY = b"Simulator Interface Packet GT7 ver 0.0"[:32]
MAGIC = 0x47375330
IV_OFFSET = 0x40
BASE_SIZE = 0x128
PACKETS_PER_SECOND = 60


@dataclass(frozen=True)
class PacketKind:
    name: str
    heartbeat: bytes
    size: int
    iv_mask: int


KIND_A = PacketKind("A", b"A", 0x128, 0xDEADBEAF)
KIND_B = PacketKind("B", b"B", 0x13C, 0xDEADBEEF)
KIND_TILDE = PacketKind("~", b"~", 0x158, 0x55FABB4F)
KIND_C = PacketKind("C", b"C", 0x170, 0xDEADBEEF)
# in a kind c packet: the clock of the lap in progress, in milliseconds
LAP_CLOCK_OFFSET = 0x15C
# the steering wheel's angle, a float in radians: read in kind C only, where a recording
# bears it out (docs/telemetry-protocol.md)
STEERING_OFFSET = 0x128
# what is under each wheel, a letter each, front left first: t for tarmac, c for a kerb,
# anything else off the road. kind c only, borne out by the same document's recordings
SURFACE_OFFSET = 0x158

KINDS = (KIND_A, KIND_B, KIND_TILDE, KIND_C)
KINDS_BY_SIZE = {kind.size: kind for kind in KINDS}
KINDS_BY_NAME = {kind.name: kind for kind in KINDS}
