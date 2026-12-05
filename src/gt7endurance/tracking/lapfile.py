"""one lap as a file, to hand to another driver or keep.

the file is json: what the lap was (its time, the packets it took, the car, the
track, the tyres, who it is from) and its trace exactly as the tracker packs
it, in base64. so a lap read back is the lap written out, bit for bit.

a file comes from somewhere else and is not trusted: everything in it is
checked before any of it is kept, the size the trace unpacks to included.
"""

import base64
import binascii
import json
import math
import re
import zlib
from dataclasses import dataclass

from gt7endurance.tracking.trace import _HEAD, MAGIC, LapTrace

FORMAT = 1
EXTENSION = ".gt7lap"
# an hour of packets: longer than any lap, and the most a file is allowed to unpack to
MOST_PACKETS = 60 * 60 * 60
MOST_MS = 60 * 60 * 1000
MOST_TEXT = 120
# bytes a packet of a trace: nine columns and the six later ones
_A_PACKET = 4 * 5 + 2 + 3 + 4 * 6


class NotALapFile(ValueError):
    pass


@dataclass(frozen=True)
class LapFile:
    duration_ms: int
    ticks: int
    number: int
    trace: LapTrace
    # the trace as it is packed, which is what is kept
    packed: bytes
    car: str = ""
    car_code: int | None = None
    track: str = ""
    track_id: int | None = None
    compound: str | None = None
    # who the lap is from, in the words of whoever wrote the file
    driver: str = ""
    written_by: str = ""
    recorded_wall_ms: int | None = None


def write(duration_ms: int, ticks: int, number: int, trace: LapTrace, *, car: str = "",
          car_code: int | None = None, track: str = "", track_id: int | None = None,
          compound: str | None = None, driver: str = "", written_by: str = "",
          recorded_wall_ms: int | None = None) -> str:
    return json.dumps({
        "gt7lap": FORMAT, "written_by": written_by, "from": driver,
        "lap": {"duration_ms": duration_ms, "ticks": ticks, "number": number,
                "recorded_wall_ms": recorded_wall_ms},
        "session": {"car": car, "car_code": car_code, "track": track, "track_id": track_id,
                    "compound": compound},
        "trace": base64.b64encode(trace.encode()).decode("ascii"),
    }, indent=1)


def file_name(track: str, car: str, duration_ms: int) -> str:
    """a name that says what the lap is, of letters, digits and dashes only."""
    minutes, rest = divmod(duration_ms, 60_000)
    parts = [re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-")[:40] for text in (track, car)]
    time = f"{minutes}-{rest // 1000:02d}-{rest % 1000:03d}"
    return "_".join([part for part in parts if part] + [time]) + EXTENSION


def _whole(value, low: int, high: int, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise NotALapFile(f"its {what} is not a number from {low} to {high}")
    return value


def _text(value) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise NotALapFile("a name in it is not text")
    # what is shown on the page is one line of ordinary characters
    return "".join(ch for ch in value if ch.isprintable()).strip()[:MOST_TEXT]


def _code(value, what: str) -> int | None:
    return None if value is None else _whole(value, 0, 2**31 - 1, what)


def _unpacked(packed: bytes) -> LapTrace:
    """the trace, refused before it is unpacked if it would come to more than a lap can."""
    if len(packed) < _HEAD.size:
        raise NotALapFile("its trace is cut short")
    magic, _, count = _HEAD.unpack_from(packed)
    if magic != MAGIC or not 0 < count <= MOST_PACKETS:
        raise NotALapFile("its trace is not a lap trace")
    most = count * _A_PACKET + 1
    unpacker = zlib.decompressobj()
    try:
        body = unpacker.decompress(packed[_HEAD.size:], most + 1)
    except zlib.error:
        raise NotALapFile("its trace cannot be unpacked") from None
    if len(body) > most or unpacker.unconsumed_tail:
        raise NotALapFile("its trace unpacks to more than its packets can hold")
    try:
        return LapTrace.decode(packed)
    except (ValueError, zlib.error, IndexError):
        raise NotALapFile("its trace is not one this version can read") from None


def read(text: str) -> LapFile:
    """a lap file's contents, checked. raises NotALapFile saying what is wrong with it."""
    try:
        said = json.loads(text)
    except (ValueError, RecursionError):
        raise NotALapFile("it is not a lap file") from None
    if not isinstance(said, dict) or said.get("gt7lap") != FORMAT:
        raise NotALapFile("it is not a lap file this version can read")
    lap, session = said.get("lap"), said.get("session") or {}
    if not isinstance(lap, dict) or not isinstance(session, dict) or not isinstance(said.get("trace"), str):
        raise NotALapFile("it is not a lap file this version can read")
    duration_ms = _whole(lap.get("duration_ms"), 1, MOST_MS, "lap time")
    ticks = _whole(lap.get("ticks"), 1, MOST_PACKETS, "count of packets")
    number = _whole(lap.get("number", 1), 1, 100_000, "lap number")
    try:
        packed = base64.b64decode(said["trace"], validate=True)
    except (binascii.Error, ValueError):
        raise NotALapFile("its trace is not whole") from None
    trace = _unpacked(packed)
    if any(after <= before for before, after in zip(trace.ticks, trace.ticks[1:])) \
            or trace.ticks[-1] > ticks + 60:
        raise NotALapFile("its trace does not go with its lap")
    later = [trace.fuel, trace.steering, *(trace.tyres or ())]
    for column in (trace.x, trace.y, trace.z, trace.speed, *(column for column in later if column)):
        if not all(math.isfinite(value) for value in column):
            raise NotALapFile("its trace has a figure in it that is not a number")
    recorded = lap.get("recorded_wall_ms")
    compound = _text(session.get("compound")) or None
    return LapFile(
        duration_ms=duration_ms, ticks=ticks, number=number, trace=trace, packed=packed,
        car=_text(session.get("car")), car_code=_code(session.get("car_code"), "car"),
        track=_text(session.get("track")), track_id=_code(session.get("track_id"), "track"),
        compound=compound, driver=_text(said.get("from")), written_by=_text(said.get("written_by")),
        recorded_wall_ms=None if recorded is None else _whole(recorded, 0, 2**53, "date"))
