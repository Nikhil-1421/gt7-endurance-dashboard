"""giving laps kept before 2026-12-05 the fuel, tyre temperatures and steering of their packets.

a trace kept before then holds nine columns. the recording made beside the
session holds every packet whole, so the rest can be read from it. a lap is
given them only when every packet its trace holds is found in the recording
with the same position and speed, bit for bit; otherwise it is left as it is.
nothing already in a trace is changed.
"""

import json
import re
import struct
from array import array
from pathlib import Path

from gt7endurance.telemetry.capture import CaptureError, CaptureReader
from gt7endurance.telemetry.crypto import DecryptError, decrypt
from gt7endurance.telemetry.protocol import KIND_C, STEERING_OFFSET
from gt7endurance.tracking.trace import LapTrace

_PLACE = struct.Struct("<3f")        # 0x04
_FUEL = struct.Struct("<f")          # 0x44
_SPEED = struct.Struct("<f")         # 0x4c
_TYRES = struct.Struct("<4f")        # 0x60
_ID = struct.Struct("<i")            # 0x70
_STEERING = struct.Struct("<f")
_NAME = re.compile(r"session-(\d+)-.*\.gt7cap$")
NONE = float("nan")
# the recordings already gone through, by name and size, kept beside them
DONE = "filled-in.json"
# and those gone through for laps that left the road
DONE_OFF_ROAD = "off-road-read.json"


def done(folder: Path, name: str = DONE) -> dict[str, int]:
    try:
        return dict(json.loads((Path(folder) / name).read_text()))
    except (OSError, ValueError):
        return {}


def note_done(folder: Path, gone_through: dict[str, int], name: str = DONE) -> None:
    try:
        (Path(folder) / name).write_text(json.dumps(gone_through, indent=1))
    except OSError:
        pass


def recordings(folder: Path) -> list[tuple[int, Path]]:
    """the recordings in a folder, each with the session it was begun for, in that order."""
    found = []
    for path in Path(folder).glob("session-*.gt7cap"):
        named = _NAME.match(path.name)
        if named:
            found.append((int(named.group(1)), path))
    return sorted(found)


def from_recording(path: Path, traces: dict[int, bytes]):
    """each lap this recording holds every packet of, as (lap id, its trace with what that adds).

    traces are given packed, by lap id, and unpacked one at a time: a night of
    races is a few hundred laps.
    """
    starts = {}
    for lap_id, packed in traces.items():
        trace = LapTrace.decode(packed)
        if len(trace):
            starts.setdefault((trace.x[0], trace.y[0], trace.z[0], trace.speed[0]), []).append(lap_id)
    ids = array("i")
    columns = {name: array("f") for name in ("x", "y", "z", "speed", "fuel", "t0", "t1", "t2", "t3",
                                             "steering")}
    begins: dict[int, list[int]] = {}
    try:
        for _, datagram in CaptureReader(path):
            try:
                kind, plain = decrypt(datagram)
            except DecryptError:
                continue
            x, y, z = _PLACE.unpack_from(plain, 0x04)
            speed = _SPEED.unpack_from(plain, 0x4C)[0]
            for lap_id in starts.get((x, y, z, speed), ()):
                begins.setdefault(lap_id, []).append(len(ids))
            ids.append(_ID.unpack_from(plain, 0x70)[0])
            temps = _TYRES.unpack_from(plain, 0x60)
            steering = _STEERING.unpack_from(plain, STEERING_OFFSET)[0] if kind is KIND_C else NONE
            for name, value in zip(columns, (x, y, z, speed, _FUEL.unpack_from(plain, 0x44)[0],
                                             *temps, steering)):
                columns[name].append(value)
    except (CaptureError, OSError):
        return

    for lap_id, at in begins.items():
        trace = LapTrace.decode(traces[lap_id])
        for begin in at:
            rows = _rows(trace, ids, columns, begin)
            if rows is not None:
                steering = tuple(columns["steering"][row] for row in rows)
                yield lap_id, trace.with_later(
                    fuel=tuple(columns["fuel"][row] for row in rows),
                    tyres=tuple(tuple(columns[name][row] for row in rows)
                                for name in ("t0", "t1", "t2", "t3")),
                    # a lap is given steering only if every packet of it had it
                    steering=None if any(value != value for value in steering) else steering)
                break


def _rows(trace: LapTrace, ids, columns, begin: int) -> list[int] | None:
    """where in the recording each packet of the trace is, if all of them are there unchanged."""
    # the first packet kept is not always the one the lap began on
    first, rows, row, last = ids[begin] - trace.ticks[0], [], begin, len(ids)
    x, y, z, speed = columns["x"], columns["y"], columns["z"], columns["speed"]
    for n, tick in enumerate(trace.ticks):
        wanted = first + tick
        while row < last and ids[row] != wanted:
            # the recording runs on in packet order: past the one wanted, it is not there
            if ids[row] > wanted or ids[row] < ids[begin]:
                return None
            row += 1
        if row >= last or (x[row], y[row], z[row], speed[row]) != (
                trace.x[n], trace.y[n], trace.z[n], trace.speed[n]):
            return None
        rows.append(row)
    return rows
