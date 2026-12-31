"""
calibrate a layout's sectors from a lap of a race the tracker already recorded.

the capture tool needs a lap driven for the purpose. this needs none: every
session the tracker follows is saved packet for packet, so any clean lap of it
will do, given the sector times the game showed for that lap.

    python -m gt7endurance.tools.sector_from_recording <recording.gt7cap> <lap> "<track>" <s1> <s2> ...

for example

    python -m gt7endurance.tools.sector_from_recording session-6.gt7cap 2 "Red Bull Ring" 23.388 40.343 27.924

it writes the lap into calibration/ in the capture tool's own format. run
tools/sector_build.py afterwards to put the layout into the sector map.

the lap is found by the sector times: of the laps with that number, the one the game
timed at what they add up to, so a recording of a whole evening will do.

the lap is checked before anything is written: every packet of it has to be
there, and the sector times typed have to add up to the lap time the game
reported for it, which catches a wrong lap number as well as a mistyped time.

recordings made with the shorter packet carry no lap clock, so the clock in
the file is counted from the packets: one packet on the packet where the lap
counter goes up, as the game's own clock reads. that holds only where the game
timed the lap at sixty packets a second, which is also checked.
"""

import csv
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from gt7endurance import catalog
from gt7endurance.telemetry import crypto
from gt7endurance.telemetry.capture import CaptureReader
from gt7endurance.telemetry.packet import decode
from gt7endurance.tools.sector_build import CAPTURES, slugify
from gt7endurance.tools.sector_capture import FIELDS

# packets kept either side of the lap, so the file shows it beginning and ending
BEFORE, AFTER = 120, 60
# the sector times are typed to the millisecond; the lap time is theirs added up
ADDS_UP_S = 0.0015


def packets(recording) -> list:
    out = []
    for _, datagram in CaptureReader(recording):
        try:
            out.append(decode(crypto.decrypt(datagram)[1]))
        except ValueError:
            continue
    return out


def the_lap(seen: list, number: int, lap_s: float) -> tuple[int, int]:
    """where the lap begins and ends in the recording.

    a recording can hold many laps of one number, one for each race or restart in it. the one
    the game timed at lap_s is taken; with none, the last driven whole.
    """
    found = None
    for at in range(1, len(seen)):
        if seen[at].lap_count == number and seen[at - 1].lap_count == number - 1:
            end = next((i for i in range(at, len(seen)) if seen[i].lap_count != number), None)
            if end is not None and seen[end].lap_count == number + 1:
                found = (at, end)
                if abs((seen[end].last_lap_ms or 0) / 1000 - lap_s) <= ADDS_UP_S:
                    break
    if found is None:
        raise ValueError(f"lap {number} is not in the recording from its start to its end")
    return found


def track_named(name: str):
    wanted = slugify(name)
    exact = [t for t in catalog.tracks().values() if slugify(t.name) == wanted]
    close = exact or [t for t in catalog.tracks().values() if wanted in slugify(t.name)]
    if len(close) != 1:
        some = ", ".join(sorted(t.name for t in close)[:8]) or "none"
        raise ValueError(f'"{name}" is not one layout in the track list. matches: {some}')
    return close[0]


def calibration(seen: list, number: int, sectors: list[float]) -> tuple[list[dict], float]:
    """the rows to write for one lap, and the lap time the game reported; raises if it will not do."""
    start, end = the_lap(seen, number, sum(sectors))
    lap = seen[start:end]
    ids = [p.packet_id for p in lap]
    if ids != list(range(ids[0], ids[0] + len(ids))) or seen[end].packet_id != ids[-1] + 1:
        raise ValueError(f"packets are missing from lap {number}: another lap is needed")
    if any(p.paused or p.loading for p in lap):
        raise ValueError(f"lap {number} was paused partway round")
    reported = seen[end].last_lap_ms
    if reported is None or reported <= 0:
        raise ValueError(f"the game reported no time for lap {number}")
    lap_s = reported / 1000
    if abs(sum(sectors) - lap_s) > ADDS_UP_S:
        raise ValueError(f"the sector times add up to {sum(sectors):.3f} but the game timed lap "
                         f"{number} at {lap_s:.3f}: a wrong lap, or a mistyped time")
    if abs(len(lap) / 60 - lap_s) > 2 / 60:
        raise ValueError(f"lap {number} took {len(lap)} packets and the game timed it at "
                         f"{lap_s:.3f}: not timed at sixty packets a second, so its clock "
                         "cannot be counted from the packets")

    # packets since the lap each packet belongs to began, counting its first as one
    clock, count = [], 0
    for at, p in enumerate(seen[:end + AFTER]):
        count = 1 if at and seen[at - 1].lap_count != p.lap_count else count + 1
        clock.append(count / 60)

    rows = []
    for at in range(max(start - BEFORE, 0), min(end + AFTER, len(seen))):
        p = seen[at]
        x, y, z = p.position
        rows.append({
            "packet_id": p.packet_id, "lap": p.lap_count, "lap_time_s": round(clock[at], 3),
            "x": round(x, 3), "y": round(y, 3), "z": round(z, 3),
            "speed_kmh": round(p.speed_kmh, 2), "rpm": round(p.engine_rpm, 1),
            "gear": p.current_gear, "suggested_gear": "",
            "throttle": round(p.throttle / 255, 4), "brake": round(p.brake / 255, 4),
            "fuel": round(p.fuel_level, 2),
            **{name: round(temp, 2) for name, temp in zip(
                ("tyre_fl", "tyre_fr", "tyre_rl", "tyre_rr"), p.tyre_temps)},
            "best_lap_s": "" if not p.best_lap_ms or p.best_lap_ms <= 0 else p.best_lap_ms / 1000,
            "last_lap_s": "" if not p.last_lap_ms or p.last_lap_ms <= 0 else p.last_lap_ms / 1000,
            "on_track": int(p.car_on_track), "paused": int(p.paused)})
    return rows, lap_s


def write(folder: Path, track, number: int, sectors: list[float], rows: list[dict], lap_s: float,
          stamp: str, source: str) -> Path:
    slug = slugify(track.name)
    out = folder / slug
    out.mkdir(parents=True, exist_ok=True)
    name = f"{slug.replace('_', '-')}_{stamp}"
    with open(out / f"{name}.csv", "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    meta = {
        "track": track.name, "recorded": stamp, "csv": f"{name}.csv", "samples": len(rows),
        "laps": {str(number): lap_s}, "best_lap_from_telemetry": lap_s, "best_lap_as_shown": lap_s,
        "sector_times": sectors, "sector_count": len(sectors),
        "source": f"lap {number} of {source}, a session the tracker recorded",
        "lap_clock": "counted from packets"}
    (out / f"{name}.json").write_text(json.dumps(meta, indent=2))
    return out / f"{name}.json"


def main() -> int:
    if len(sys.argv) < 6:
        print(__doc__.strip())
        return 2
    recording, number, name = Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
    sectors = [float(value) for value in sys.argv[4:]]
    try:
        track = track_named(name)
        if track.sectors and track.sectors != len(sectors):
            raise ValueError(f"{track.name} has {track.sectors} sectors, and {len(sectors)} times "
                             "were given")
        rows, lap_s = calibration(packets(recording), number, sectors)
    except ValueError as error:
        print(f"not written: {error}")
        return 1
    # the tracker names a recording by when it began
    named = re.search(r"(\d{8}-\d{6})", recording.name)
    stamp = named.group(1) if named else \
        datetime.fromtimestamp(recording.stat().st_mtime).strftime("%Y%m%d-%H%M%S")
    written = write(CAPTURES, track, number, sectors, rows, lap_s, stamp, recording.name)
    print(f"{track.name}: lap {number}, {lap_s:.3f}, {len(sectors)} sectors, written to {written}")
    print("now run: python -m gt7endurance.tools.sector_build")
    return 0


if __name__ == "__main__":
    sys.exit(main())
