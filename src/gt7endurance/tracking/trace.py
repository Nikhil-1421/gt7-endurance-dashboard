"""the trace of one lap: where the car was and what it was doing, packet by packet.

every packet of a lap seen from its start is kept as it arrived: position,
speed, engine speed, throttle, brake and gear, each with the number of packets
since the lap began, and since 2026-12-05 the fuel on board, the four tyre
temperatures and, from the long packet, the steering wheel's angle. nothing is
smoothed, thinned or filled in. packets that never arrived leave a gap in the
packet count and no sample.

a lap is stored as one compressed block. the numbers are kept bit for bit:
each column is stored as the change from one packet to the next, which is
small, with its bytes regrouped so that the ones that hardly change sit
together.

format 1 is the first nine columns. format 2 adds a byte saying which of fuel,
tyres and steering follow, then those. a lap with none of them is written as
format 1, and both are read.
"""

import struct
import zlib
from dataclasses import dataclass

MAGIC = b"GT7T"
FORMAT, FORMAT_MORE = 1, 2
# which of the later columns a format 2 trace holds
_FUEL, _TYRES, _STEERING = 1, 2, 4
WHEELS = 4
_HEAD = struct.Struct("<4sBI")
# whole columns of 32 bits, then 16, then 8
_WORDS = ("ticks", "x", "y", "z", "speed")
_FLOATS = ("x", "y", "z", "speed")
_BYTES = ("throttle", "brake", "gear")
FIRST = ("ticks", "x", "y", "z", "speed", "rpm", "throttle", "brake", "gear")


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
    # the later columns; None in a lap kept before they were, or from a packet without them
    fuel: tuple[float, ...] | None = None
    # front left, front right, rear left, rear right: a column each, degrees
    tyres: tuple[tuple[float, ...], ...] | None = None
    # radians at the steering wheel
    steering: tuple[float, ...] | None = None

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
            body.append(_packed(column, count) if name in _FLOATS else _shuffled(_changes(column), 4))
        body.append(_shuffled([min(max(v, 0), 0xFFFF) for v in self.rpm], 2))
        body.extend(bytes(min(max(v, 0), 0xFF) for v in getattr(self, name)) for name in _BYTES)
        later = self._later()
        if later:
            kept = sum(flag for flag, _ in later)
            body.append(bytes([kept]))
            body.extend(_packed(column, count) for _, columns in later for column in columns)
        version = FORMAT_MORE if later else FORMAT
        return _HEAD.pack(MAGIC, version, count) + zlib.compress(b"".join(body), 6)

    def _later(self) -> list[tuple[int, tuple]]:
        found = ((_FUEL, self.fuel and (self.fuel,)), (_TYRES, self.tyres),
                 (_STEERING, self.steering and (self.steering,)))
        return [(flag, columns) for flag, columns in found if columns]

    @classmethod
    def decode(cls, data: bytes) -> "LapTrace":
        magic, version, count = _HEAD.unpack_from(data)
        if magic != MAGIC or version not in (FORMAT, FORMAT_MORE):
            raise ValueError("not a lap trace this program can read")
        body = zlib.decompress(data[_HEAD.size:])
        first = count * (4 * len(_WORDS) + 2 + len(_BYTES))
        kept = body[first] if version == FORMAT_MORE and len(body) > first else 0
        floats = bool(kept & _FUEL) + WHEELS * bool(kept & _TYRES) + bool(kept & _STEERING)
        if len(body) != first + (version == FORMAT_MORE) + 4 * count * floats \
                or (version == FORMAT_MORE and not floats) or kept >> 3:
            raise ValueError("a lap trace of the wrong length")
        columns, at = {}, 0

        def words():
            nonlocal at
            at += 4 * count
            return _summed(_unshuffled(body[at - 4 * count:at], 4, count))

        def floats_next():
            return struct.unpack(f"<{count}f", struct.pack(f"<{count}I", *words()))

        for name in _WORDS:
            columns[name] = floats_next() if name in _FLOATS else tuple(words())
        columns["rpm"] = tuple(_unshuffled(body[at:at + 2 * count], 2, count))
        at += 2 * count
        for name in _BYTES:
            columns[name] = tuple(body[at:at + count])
            at += count
        at += 1
        if kept & _FUEL:
            columns["fuel"] = floats_next()
        if kept & _TYRES:
            columns["tyres"] = tuple(floats_next() for _ in range(WHEELS))
        if kept & _STEERING:
            columns["steering"] = floats_next()
        return cls(**columns)

    def with_later(self, fuel=None, tyres=None, steering=None) -> "LapTrace":
        """this lap with the later columns given; the first nine are never touched."""
        return LapTrace(*(getattr(self, name) for name in FIRST), fuel=fuel or self.fuel,
                        tyres=tyres or self.tyres, steering=steering or self.steering)


def _packed(column, count: int) -> bytes:
    """a column of single-precision numbers, bit for bit."""
    return _shuffled(_changes(struct.unpack(f"<{count}I", struct.pack(f"<{count}f", *column))), 4)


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
                           packet.current_gear, packet.fuel_level, *packet.tyre_temps,
                           packet.steering_rad))

    def take(self) -> LapTrace | None:
        """the lap that has just ended; None when it was not seen from its start."""
        rows, self._rows = self._rows, []
        if self._start is None or not rows:
            return None
        columns = [tuple(column) for column in zip(*rows)]
        first, fuel, tyres, steering = columns[:9], columns[9], columns[10:14], columns[14]
        # steering is kept only for a lap that had it in every packet
        return LapTrace(*first, fuel=fuel, tyres=tuple(tyres),
                        steering=None if None in steering else steering)
