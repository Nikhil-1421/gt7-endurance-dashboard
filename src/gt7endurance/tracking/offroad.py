"""laps on which the car left the road: all four wheels off the tarmac and the kerbs at once.

the game says nothing of penalties or track limits. its longest packet says
what is under each wheel, and over a hundred laps recorded in lobbies that was
tarmac or kerb under at least one of them all the way round, but for a packet
now and then and the laps on which the car went off. so such a lap can be told,
and what it cannot tell is named: a cut across tarmac outside the lines, a
penalty for contact, and any session with a shorter packet.
"""

import struct
from pathlib import Path

from gt7endurance.telemetry.capture import CaptureError, CaptureReader
from gt7endurance.telemetry.crypto import DecryptError, decrypt
from gt7endurance.telemetry.packet import FLAG_CAR_ON_TRACK
from gt7endurance.telemetry.protocol import KIND_C, SURFACE_OFFSET

# fewer packets in a row than this, a tenth of a second, is a wheel or two in the air
# over a kerb: the recordings hold ones, and a five in the first moment of a crash
OFF_PACKETS = 6
_ON_THE_ROAD = frozenset(b"TC")
_ID = struct.Struct("<i")            # 0x70
_LAP = struct.Struct("<h")           # 0x74
_FLAGS = struct.Struct("<H")         # 0x8e


def all_off(surfaces: bytes) -> bool:
    return not _ON_THE_ROAD.intersection(surfaces)


class OffRoad:
    """how long the car was off the road on the lap in progress."""

    def __init__(self, whole: bool = False):
        self._packets = self._run = 0
        # the lap was seen from its start, and every packet said what was under the wheels
        self._whole = whole

    def feed(self, surfaces: bytes | None) -> bool:
        """take one packet; true while the car is off the road."""
        if surfaces is None or 0 in surfaces:
            self._whole = False
            return False
        if not all_off(surfaces):
            self._run = 0
            return False
        self._run += 1
        if self._run >= OFF_PACKETS:
            self._packets += OFF_PACKETS if self._run == OFF_PACKETS else 1
            return True
        return False

    def ms(self) -> int | None:
        """milliseconds off the road so far; None when none was seen and not all was."""
        return round(self._packets * 1001 / 60) if self._packets or self._whole else None


def from_recording(path: Path, wanted: dict[int, int]) -> dict[int, int]:
    """the time off the road on laps already stored, by lap id, read from their recording.

    wanted is the lap id by the packet each lap ended on. only a lap this
    recording holds from its first packet to its last is answered for.
    """
    found, lap, off, whole, last = {}, None, OffRoad(), False, None
    try:
        for _, datagram in CaptureReader(path):
            try:
                kind, plain = decrypt(datagram)
            except DecryptError:
                continue
            packet_id = _ID.unpack_from(plain, 0x70)[0]
            if kind is not KIND_C or not _FLAGS.unpack_from(plain, 0x8E)[0] & FLAG_CAR_ON_TRACK:
                lap, whole = None, False
                continue
            now = _LAP.unpack_from(plain, 0x74)[0]
            if last is not None and packet_id != last + 1:
                whole = False
            last = packet_id
            if now != lap:
                if whole and now == lap + 1 and packet_id in wanted:
                    found[wanted[packet_id]] = off.ms()
                whole = lap is not None and now == lap + 1
                lap = now
                off = OffRoad(whole)
            off.feed(plain[SURFACE_OFFSET:SURFACE_OFFSET + 4])
    except (CaptureError, OSError):
        pass
    return found
