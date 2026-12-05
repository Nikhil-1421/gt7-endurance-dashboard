"""a lap cut into corners, from the lap's own trace.

a corner is where the car slows down: its speed falls by at least SWING from a
high to a low. no map of the track is used, so it works on any layout, and a
bend taken without slowing is not a corner. two lows with less than SWING of
speed regained between them, as in most chicanes, are one corner.

each corner has four places in the lap:

    begins    the last packet at which the car was still at the speed it had
              before slowing
    slowest   the packet of lowest speed
    exit      the first packet after that from which the throttle is held
              full for half a second
    ends      where the next corner begins; the last packet for the last one

begins to ends tile the lap from the first corner on, so the straight after a
corner belongs to it: what a poor exit costs shows up there.
"""

import math
from dataclasses import dataclass

from gt7endurance.tracking.trace import LapTrace

# metres a second: 10 km/h
SWING = 10 / 3.6
# still "at the speed it had": within 1 km/h of the high
AT_SPEED = 1 / 3.6
# of 255
FULL_THROTTLE = 250
# packets the throttle is held full for the car to be out of the corner
HELD = 30


@dataclass(frozen=True)
class Corner:
    number: int
    # each a place in the trace, counted in its packets
    begins: int
    slowest: int
    exit: int
    ends: int


def turns(values, swing: float) -> list[tuple[int, bool]]:
    """the highs and lows of a line, as (place, whether a high): each is at least swing
    from the one before it. where the line ends is not a turn."""
    found, low, high, rising = [], 0, 0, None
    for at, value in enumerate(values):
        if value < values[low]:
            low = at
        if value > values[high]:
            high = at
        if rising is not False and value < values[high] - swing:
            found.append((high, True))
            low, rising = at, False
        elif rising is not True and value > values[low] + swing:
            found.append((low, False))
            high, rising = at, True
    # where the line begins is not a turn either: a lap that crosses the line gathering
    # speed is not at a low there
    return found[1:] if found and found[0][0] == 0 else found


def corners(trace: LapTrace) -> list[Corner]:
    speed, last = trace.speed, len(trace) - 1
    found = turns(speed, SWING)
    cut = []
    for n, (slowest, is_high) in enumerate(found):
        if is_high:
            continue
        # a lap that begins with the car already slowing has no high before its first low
        high = found[n - 1][0] if n and found[n - 1][1] else 0
        begins = max(at for at in range(high, slowest + 1) if speed[at] >= speed[high] - AT_SPEED)
        cut.append((begins, slowest))
    out = []
    for n, (begins, slowest) in enumerate(cut):
        ends = cut[n + 1][0] if n + 1 < len(cut) else last
        out.append(Corner(n + 1, begins, slowest, _exit(trace.throttle, slowest, ends), ends))
    return out


def _exit(throttle, slowest: int, ends: int) -> int:
    held = 0
    for at in range(slowest, ends + 1):
        held = held + 1 if throttle[at] >= FULL_THROTTLE else 0
        if held == HELD:
            return at - HELD + 1
    return ends


def distances(trace: LapTrace) -> list[float]:
    """metres driven from the lap's first packet to each of its packets, over the map."""
    out, total = [0.0], 0.0
    for at in range(1, len(trace)):
        total += math.hypot(trace.x[at] - trace.x[at - 1], trace.z[at] - trace.z[at - 1])
        out.append(total)
    return out
