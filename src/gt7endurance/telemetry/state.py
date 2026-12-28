"""latest valid telemetry state and packet sequencing.

packets are ordered by the game's packet id. a repeated or late packet is
dropped so that nothing downstream can see the same packet twice or see
state move backwards.

a lower id is taken as a new stream (game restarted) only when it is far
behind the last one or arrives after a silence. a new stream can therefore
repeat ids seen before, which is why lap tracking must also guard on lap
number and never rely on packet ids alone.
"""

from dataclasses import asdict, dataclass
from enum import Enum

from .packet import TelemetryPacket
from .protocol import PACKETS_PER_SECOND

REORDER_WINDOW_PACKETS = 10 * PACKETS_PER_SECOND
RESTART_SILENCE_NS = 2_000_000_000


class Sequencing(Enum):
    ACCEPTED = "accepted"
    DUPLICATE = "duplicate"
    OUT_OF_ORDER = "out_of_order"


@dataclass(frozen=True, slots=True)
class IngestResult:
    sequencing: Sequencing
    missed: int = 0
    restarted: bool = False

    @property
    def accepted(self) -> bool:
        return self.sequencing is Sequencing.ACCEPTED


@dataclass(slots=True)
class TelemetryStats:
    datagrams: int = 0
    accepted: int = 0
    duplicates: int = 0
    out_of_order: int = 0
    missed: int = 0
    stream_restarts: int = 0
    unsupported_length: int = 0
    bad_magic: int = 0
    invalid: int = 0

    @property
    def rejected(self) -> int:
        """datagrams that were not the game's telemetry as it sends it."""
        return self.unsupported_length + self.bad_magic + self.invalid

    def as_dict(self) -> dict:
        return asdict(self)


class TelemetryState:
    def __init__(self):
        self.stats = TelemetryStats()
        self.latest: TelemetryPacket | None = None
        self.latest_received_ns: int | None = None

    def ingest(self, packet: TelemetryPacket, now_ns: int) -> IngestResult:
        if self.latest is None:
            return self._accept(packet, now_ns)

        last_id = self.latest.packet_id
        if packet.packet_id == last_id:
            self.stats.duplicates += 1
            return IngestResult(Sequencing.DUPLICATE)

        if packet.packet_id > last_id:
            return self._accept(packet, now_ns, missed=packet.packet_id - last_id - 1)

        if self._is_restart(packet, now_ns):
            self.stats.stream_restarts += 1
            return self._accept(packet, now_ns, restarted=True)

        self.stats.out_of_order += 1
        return IngestResult(Sequencing.OUT_OF_ORDER)

    def _is_restart(self, packet: TelemetryPacket, now_ns: int) -> bool:
        behind = self.latest.packet_id - packet.packet_id
        silent_ns = now_ns - self.latest_received_ns
        return behind > REORDER_WINDOW_PACKETS or silent_ns >= RESTART_SILENCE_NS

    def _accept(self, packet, now_ns, missed=0, restarted=False) -> IngestResult:
        self.latest = packet
        self.latest_received_ns = now_ns
        self.stats.accepted += 1
        self.stats.missed += missed
        return IngestResult(Sequencing.ACCEPTED, missed=missed, restarted=restarted)
