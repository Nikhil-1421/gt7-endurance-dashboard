"""the trace of one lap: where the car was and what it was doing, packet by packet.

every packet of a lap seen from its start is kept as it arrived: position,
speed, engine speed, throttle, brake and gear, each with the number of packets
since the lap began. nothing is smoothed, thinned or filled in. packets that
never arrived leave a gap in the packet count and no sample.

a lap is stored as one compressed block. the numbers are kept bit for bit:
each column is stored as the change from one packet to the next, which is
small, with its bytes regrouped so that the ones that hardly change sit
together. a two-and-a-half-minute lap comes to about 60 kB.
"""

import struct
import zlib
from dataclasses import dataclass

MAGIC = b"GT7T"
FORMAT = 1
_HEAD = struct.Struct("<4sBI")
# whole columns of 32 bits, then 16, then 8
_WORDS = ("ticks", "x", "y", "z", "speed")
_FLOATS = ("x", "y", "z", "speed")
_BYTES = ("throttle", "brake", "gear")


@dataclass(frozen=True)
class LapTrace:
    # packets since the one on which the lap began
    ticks: tuple[int, ...]
    x: tuple[float, ...]
    y: tuple[float, ...]
    z: tuple[float, ...]
    # metres a second
    speed: tuple[float, ...]
    rpm: tuple[int, ...]
    # 0 to 255, as the game sends them
    throttle: tuple[int, ...]
    brake: tuple[int, ...]
    gear: tuple[int, ...]

    def __len__(self) -> int:
        return len(self.ticks)

    @property
    def missed(self) -> int:
        """packets of the lap that never arrived, up to the last one that did."""
        return self.ticks[-1] + 1 - len(self.ticks) if self.ticks else 0

    def encode(self) -> bytes:
        count = len(self)
        body = []
        for name in _WORDS:
            column = getattr(self, name)
            if name in _FLOATS:
                column = struct.unpack(f"<{count}I", struct.pack(f"<{count}f", *column))
            body.append(_shuffled(_changes(column), 4))
        body.append(_shuffled([min(max(v, 0), 0xFFFF) for v in self.rpm], 2))
        body.extend(bytes(min(max(v, 0), 0xFF) for v in getattr(self, name)) for name in _BYTES)
        return _HEAD.pack(MAGIC, FORMAT, count) + zlib.compress(b"".join(body), 6)

    @classmethod
    def decode(cls, data: bytes) -> "LapTrace":
        magic, version, count = _HEAD.unpack_from(data)
        if magic != MAGIC or version != FORMAT:
            raise ValueError("not a lap trace this program can read")
        body = zlib.decompress(data[_HEAD.size:])
        if len(body) != count * (4 * len(_WORDS) + 2 + len(_BYTES)):
            raise ValueError("a lap trace of the wrong length")
        columns, at = {}, 0
        for name in _WORDS:
            words = _summed(_unshuffled(body[at:at + 4 * count], 4, count))
            at += 4 * count
            if name in _FLOATS:
                words = struct.unpack(f"<{count}f", struct.pack(f"<{count}I", *words))
            columns[name] = tuple(words)
        columns["rpm"] = tuple(_unshuffled(body[at:at + 2 * count], 2, count))
        at += 2 * count
        for name in _BYTES:
            columns[name] = tuple(body[at:at + count])
            at += count
        return cls(**columns)


def _changes(column) -> list[int]:
    return [(value - before) & 0xFFFFFFFF for before, value in zip((0, *column), column)]


def _summed(changes) -> list[int]:
    out, total = [], 0
    for change in changes:
        total = (total + change) & 0xFFFFFFFF
        out.append(total)
    return out


def _shuffled(values, width: int) -> bytes:
    packed = struct.pack(f"<{len(values)}{'I' if width == 4 else 'H'}", *values)
    return b"".join(packed[byte::width] for byte in range(width))


def _unshuffled(data: bytes, width: int, count: int) -> tuple[int, ...]:
    packed = bytearray(len(data))
    for byte in range(width):
        packed[byte::width] = data[byte * count:(byte + 1) * count]
    return struct.unpack(f"<{count}{'I' if width == 4 else 'H'}", bytes(packed))


class TraceRecorder:
    """collects the packets of the lap in progress."""

    def __init__(self):
        self._start: int | None = None
        self._rows: list[tuple] = []

    def lap_started(self, packet_id: int) -> None:
        """the lap counter went up on this packet."""
        self._start = packet_id
        self._rows = []

    def lost(self) -> None:
        """the start of the lap in progress was not seen: it gets no trace."""
        self._start = None
        self._rows = []

    def add(self, packet) -> None:
        if self._start is None or packet.packet_id < self._start:
            return
        x, y, z = packet.position
        self._rows.append((packet.packet_id - self._start, x, y, z, packet.speed_mps,
                           round(packet.engine_rpm), packet.throttle, packet.brake,
                           packet.current_gear))

    def take(self) -> LapTrace | None:
        """the lap that has just ended; None when it was not seen from its start."""
        rows, self._rows = self._rows, []
        if self._start is None or not rows:
            return None
        return LapTrace(*(tuple(column) for column in zip(*rows)))
