"""datagram -> decrypt -> decode -> validate -> sequence.

pure and synchronous: no sockets and no clock. the caller supplies the
monotonic receive time, so live reception, capture replay and tests all run
through exactly the same code.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Callable

from . import crypto
from .packet import PacketDecodeError, TelemetryPacket, decode
from .state import Sequencing, TelemetryState
from .validation import validate


class Outcome(Enum):
    ACCEPTED = "accepted"
    DUPLICATE = "duplicate"
    OUT_OF_ORDER = "out_of_order"
    UNSUPPORTED_LENGTH = "unsupported_length"
    BAD_MAGIC = "bad_magic"
    INVALID = "invalid"


_FROM_SEQUENCING = {
    Sequencing.ACCEPTED: Outcome.ACCEPTED,
    Sequencing.DUPLICATE: Outcome.DUPLICATE,
    Sequencing.OUT_OF_ORDER: Outcome.OUT_OF_ORDER,
}


@dataclass(frozen=True, slots=True)
class TelemetrySample:
    """one accepted packet, in order, delivered exactly once."""

    packet: TelemetryPacket
    received_ns: int
    missed_before: int
    stream_restarted: bool


class TelemetryPipeline:
    def __init__(self, on_sample: Callable[[TelemetrySample], None] | None = None):
        self.state = TelemetryState()
        self.on_sample = on_sample
        self.last_invalid: tuple[str, ...] = ()

    @property
    def stats(self):
        return self.state.stats

    def feed(self, datagram: bytes, now_ns: int) -> Outcome:
        stats = self.state.stats
        stats.datagrams += 1

        try:
            _, plain = crypto.decrypt(datagram)
        except crypto.DecryptError as exc:
            if exc.reason == crypto.UNSUPPORTED_LENGTH:
                stats.unsupported_length += 1
                return Outcome.UNSUPPORTED_LENGTH
            stats.bad_magic += 1
            return Outcome.BAD_MAGIC

        try:
            packet = decode(plain)
        except PacketDecodeError as exc:
            return self._invalid((str(exc),))

        issues = validate(packet)
        if issues:
            return self._invalid(issues)

        result = self.state.ingest(packet, now_ns)
        if result.accepted and self.on_sample is not None:
            self.on_sample(TelemetrySample(packet, now_ns, result.missed, result.restarted))
        return _FROM_SEQUENCING[result.sequencing]

    def _invalid(self, issues: tuple[str, ...]) -> Outcome:
        self.state.stats.invalid += 1
        self.last_invalid = issues
        return Outcome.INVALID
