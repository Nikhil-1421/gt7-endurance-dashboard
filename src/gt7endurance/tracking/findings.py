"""what two laps did, side by side, corner by corner.

lap a is the lap the other is set against; lap b is the lap looked at. for each
of lap a's corners, and for the lap as a whole, this gives rows of three
things: lap a's figure, lap b's figure, and lap b against lap a.

every row is a measurement read from the two traces. nothing here says why a
difference is there or what to do about it, and a difference smaller than the
packets can tell apart is given as "the same". places are metres along lap a's
road, so "earlier" is nearer the start of the lap.
"""

import math

from gt7endurance.tracking.against import Along, pieces
from gt7endurance.tracking.corners import FULL_THROTTLE, HELD, Corner

# of 255: a pedal under a twentieth of its travel is not pressed
PRESSED = 13
# how far before the place lap a begins to slow a lap is looked at for its braking
BEFORE_M = 150.0
# and how far past lap a's exit for its slowest point
AFTER_M = 100.0
# radians at the wheel: 15 degrees
TURNED = math.radians(15)
# two places are told apart only if further apart than this, and than two packets' travel
SAME_M = 2.0
SAME_LINE_M = 0.5
SAME_S = 0.1
SAME_LAP_S = 0.0005
SAME_FUEL = 0.5
ORDINALS = ("neutral", "1st", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th", "9th")


def metres(value: float) -> str:
    return f"{round(value):,} m"


def kmh(mps: float) -> str:
    return f"{round(mps * 3.6)} km/h"


def _row(what: str, a: str = "", b: str = "", against: str = "") -> dict:
    return {"what": what, "a": a, "b": b, "against": against}


def _place_row(what: str, a: float | None, b: float | None, speed: float, none: str) -> dict | None:
    """a row for a place each lap did something at; none is what a lap that did not do it is given."""
    if a is None and b is None:
        return None
    if a is None or b is None:
        return _row(what, none if a is None else metres(a), none if b is None else metres(b),
                    "only B" if a is None else "only A")
    apart = b - a
    if abs(apart) < max(SAME_M, 2 * speed / 60):
        return _row(what, metres(a), metres(b), "the same")
    return _row(what, metres(a), metres(b), f"{round(abs(apart))} m {'later' if apart > 0 else 'earlier'}")


def _speed_against(a: float, b: float) -> str:
    apart = round(b * 3.6) - round(a * 3.6)
    return "the same" if not apart else f"{abs(apart)} km/h {'faster' if apart > 0 else 'slower'}"


def _seconds_against(a: float, b: float, more: str, less: str, same: float = SAME_S, digits: int = 1) -> str:
    apart = b - a
    return "the same" if abs(apart) < same else f"{abs(apart):.{digits}f} s {more if apart > 0 else less}"


class _Lap:
    """one of the two laps over one corner of lap a."""

    def __init__(self, lap: Along, floor_m: float, corner_m: tuple[float, float, float, float]):
        self.lap, self.trace = lap, lap.trace
        begins, slowest, exit_m, ends = corner_m
        self.piece = lap.packets(begins, ends)
        self.after = lap.packets(exit_m, ends)
        # its slowest is looked for from where lap a begins to slow to a little past lap a's
        # exit; its braking and turning in from some way before that
        self.corner = lap.packets(begins, min(ends, exit_m + AFTER_M))
        self.start = lap.packets(floor_m, ends).start if self.corner else 0
        speeds = self.trace.speed
        self.slowest = min(self.corner, key=lambda at: speeds[at], default=None)

    def where(self, packet: int | None) -> float | None:
        return None if packet is None else self.lap.where(packet)

    def braking(self) -> tuple[int | None, int | None]:
        """the packet the brake goes on for this corner, and the packet it is off for the last
        time: a brake let go and pressed again before the slowest point is one braking."""
        if self.slowest is None:
            return None, None
        brake, on, off = self.trace.brake, None, None
        # still on from the corner before is not this corner's braking
        at = self.start
        while at <= self.slowest and brake[at] >= PRESSED:
            at += 1
        for at in range(at, self.corner.stop):
            pressed = brake[at] >= PRESSED
            if pressed and at <= self.slowest:
                on, off = at if on is None else on, None
            elif on is not None and off is None and not pressed:
                off = at
            if at > self.slowest and off is not None:
                break
        return on, off

    def full_throttle(self) -> int | None:
        """the first packet after the slowest from which the throttle is held full."""
        if self.slowest is None:
            return None
        held = 0
        for at in range(self.slowest, self.piece.stop):
            held = held + 1 if self.trace.throttle[at] >= FULL_THROTTLE else 0
            if held == HELD:
                return at - HELD + 1
        return None

    def on_neither_pedal(self) -> float:
        trace = self.trace
        packets = sum(1 for at in self.piece if trace.throttle[at] < PRESSED and trace.brake[at] < PRESSED)
        return packets * self.lap.tick_s

    def turned(self, way: float) -> int | None:
        """the first packet the wheel goes past 15 degrees the way the corner goes, having
        been short of that."""
        if self.slowest is None or self.trace.steering is None:
            return None
        steering, short = self.trace.steering, False
        for at in range(self.start, self.slowest + 1):
            if steering[at] * way < TURNED:
                short = True
            elif short:
                return at
        return None

    def fastest_after(self) -> float | None:
        return max((self.trace.speed[at] for at in self.after), default=None)


def corner_rows(a: Along, b: Along, corner: Corner, before: Corner | None, piece: dict) -> list[dict]:
    at = tuple(a.where(packet) for packet in (corner.begins, corner.slowest, corner.exit, corner.ends))
    begins, slowest_m, exit_m, ends = at
    # not so far back as to take in the braking for the corner before
    floor = max(begins - BEFORE_M, a.where(before.exit) if before else 0.0)
    one, two = _Lap(a, floor, at), _Lap(b, floor, at)
    rows = []
    if piece.get("lost_s") is not None:
        rows.append(_row("Time from here to the next corner", f"{piece['a_s']:.3f} s", f"{piece['b_s']:.3f} s",
                         _seconds_against(piece["a_s"], piece["b_s"], "slower", "faster", 0.0005, 3)))
    if one.slowest is None or two.slowest is None:
        return rows
    speed = a.trace.speed[corner.begins]
    (a_on, a_off), (b_on, b_off) = one.braking(), two.braking()
    rows.append(_place_row("Brakes on", one.where(a_on), two.where(b_on), speed, "does not brake"))
    if a_on is not None and b_on is not None:
        rows.append(_place_row("Brakes off", one.where(a_off), two.where(b_off),
                               a.trace.speed[corner.slowest], "still on"))
    a_low, b_low = a.trace.speed[one.slowest], b.trace.speed[two.slowest]
    rows.append(_row("Slowest", f"{kmh(a_low)} at {metres(one.where(one.slowest))}",
                     f"{kmh(b_low)} at {metres(two.where(two.slowest))}", _speed_against(a_low, b_low)))
    a_gear, b_gear = a.trace.gear[one.slowest], b.trace.gear[two.slowest]
    if a_gear < len(ORDINALS) and b_gear < len(ORDINALS):
        rows.append(_row("Gear at its slowest", ORDINALS[a_gear], ORDINALS[b_gear],
                         "the same" if a_gear == b_gear else "higher" if b_gear > a_gear else "lower"))
    rows.append(_place_row("Full throttle from", one.where(one.full_throttle()), two.where(two.full_throttle()),
                           a_low, "not before the next corner"))
    a_coast, b_coast = one.on_neither_pedal(), two.on_neither_pedal()
    rows.append(_row("On neither pedal", f"{a_coast:.1f} s", f"{b_coast:.1f} s",
                     _seconds_against(a_coast, b_coast, "longer", "shorter")))
    if a.trace.steering is not None and b.trace.steering is not None \
            and abs(a.trace.steering[one.slowest]) >= TURNED:
        way = math.copysign(1.0, a.trace.steering[one.slowest])
        a_turned, b_turned = one.turned(way), two.turned(way)
        # only where both laps have such a moment: a wheel held over from the corner before has none
        if a_turned is not None and b_turned is not None:
            rows.append(_place_row(f"Wheel past 15° to the {'left' if way > 0 else 'right'}",
                                   one.where(a_turned), two.where(b_turned), speed, ""))
    rows.append(_line_row(a, b, one.slowest))
    a_top, b_top = one.fastest_after(), two.fastest_after()
    if a_top is not None and b_top is not None:
        rows.append(_row("Fastest before the next corner", kmh(a_top), kmh(b_top), _speed_against(a_top, b_top)))
    return [row for row in rows if row is not None]


def _line_row(a: Along, b: Along, packet: int) -> dict | None:
    """how far to one side of lap a's line lap b is, where lap a is slowest."""
    trace, last = a.trace, len(a.trace) - 1
    metre = a.where(packet)
    bx, bz = b.read(b.trace.x, metre), b.read(b.trace.z, metre)
    back, on = max(packet - 2, 0), min(packet + 2, last)
    hx, hz = trace.x[on] - trace.x[back], trace.z[on] - trace.z[back]
    length = math.hypot(hx, hz)
    if bx is None or bz is None or not length:
        return None
    # on the map as the game gives it, x to the right and z downward, a turn to the right is clockwise
    across = (hx * (bz - trace.z[packet]) - hz * (bx - trace.x[packet])) / length
    if abs(across) < SAME_LINE_M:
        return _row("Line where A is slowest", against="the same")
    return _row("Line where A is slowest", against=f"{abs(across):.1f} m to the {'right' if across > 0 else 'left'} of A")


def like_for_like(a: Along, b: Along, about: tuple[dict, dict]) -> list[dict]:
    """what the two laps were driven with: the car, the tyres and how many laps they had done,
    and the fuel on board as each lap began. about is, for each lap, what its session holds
    of it: "car", "compound" and "tyre_laps", any of them None where it is not known."""
    one, two = about
    rows = []
    if one.get("car") or two.get("car"):
        rows.append(_row("Car", one.get("car") or "not known", two.get("car") or "not known",
                         "" if not (one.get("car") and two.get("car")) else
                         "the same" if one["car"] == two["car"] else "another car"))
    if one.get("compound") or two.get("compound"):
        both = one.get("compound") and two.get("compound")
        rows.append(_row("Tyres", one.get("compound") or "not entered", two.get("compound") or "not entered",
                         "" if not both else "the same" if one["compound"] == two["compound"]
                         else "another compound"))
        if both and one.get("tyre_laps") and two.get("tyre_laps"):
            apart = two["tyre_laps"] - one["tyre_laps"]
            rows.append(_row("Laps on those tyres, this one counted", str(one["tyre_laps"]), str(two["tyre_laps"]),
                             "the same" if not apart else f"{abs(apart)} {'more' if apart > 0 else 'fewer'}"))
    if a.trace.fuel and b.trace.fuel:
        first, second = a.trace.fuel[0], b.trace.fuel[0]
        apart = second - first
        rows.append(_row("Fuel on board as the lap began", f"{first:.1f} l", f"{second:.1f} l",
                         "the same" if abs(apart) < SAME_FUEL else f"{abs(apart):.1f} l {'more' if apart > 0 else 'less'}"))
    return rows


def lap_rows(a: Along, b: Along, a_ms: int | None, b_ms: int | None,
             about: tuple[dict, dict] | None = None) -> list[dict]:
    rows = []
    if a_ms and b_ms:
        rows.append(_row("Lap time", _lap_time(a_ms), _lap_time(b_ms),
                         _seconds_against(a_ms / 1000, b_ms / 1000, "slower", "faster", SAME_LAP_S, 3)))
    if about:
        rows.extend(like_for_like(a, b, about))
    figures = []
    for lap in (a, b):
        trace, count = lap.trace, len(lap.trace)
        figures.append({
            "full": sum(1 for v in trace.throttle if v >= FULL_THROTTLE) / count,
            "braking": sum(1 for v in trace.brake if v >= PRESSED) * lap.tick_s,
            "neither": sum(1 for t, v in zip(trace.throttle, trace.brake) if t < PRESSED and v < PRESSED) * lap.tick_s,
            "fastest": max(trace.speed), "slowest": min(trace.speed)})
    one, two = figures
    share = round(100 * two["full"]) - round(100 * one["full"])
    rows.append(_row("At full throttle", f"{round(100 * one['full'])}% of the lap", f"{round(100 * two['full'])}% of the lap",
                     "the same" if not share else f"{abs(share)} points {'more' if share > 0 else 'less'}"))
    rows.append(_row("On the brakes", f"{one['braking']:.1f} s", f"{two['braking']:.1f} s",
                     _seconds_against(one["braking"], two["braking"], "longer", "shorter")))
    rows.append(_row("On neither pedal", f"{one['neither']:.1f} s", f"{two['neither']:.1f} s",
                     _seconds_against(one["neither"], two["neither"], "longer", "shorter")))
    rows.append(_row("Fastest", kmh(one["fastest"]), kmh(two["fastest"]), _speed_against(one["fastest"], two["fastest"])))
    rows.append(_row("Slowest", kmh(one["slowest"]), kmh(two["slowest"]), _speed_against(one["slowest"], two["slowest"])))
    return rows


def _lap_time(ms: int) -> str:
    minutes, rest = divmod(ms, 60_000)
    return f"{minutes}:{rest / 1000:06.3f}"


def compare(a: Along, b: Along, cut: list[Corner], a_ms: int | None = None, b_ms: int | None = None,
            about: tuple[dict, dict] | None = None) -> dict:
    """the whole of it: the lap's rows, and lap a's corners each with its time and its rows."""
    found = pieces(a, b, cut)
    by_number = {corner.number: (corner, cut[n - 1] if n else None) for n, corner in enumerate(cut)}
    for piece in found:
        if piece["number"]:
            corner, before = by_number[piece["number"]]
            piece.update(begins_m=a.where(corner.begins), slowest_m=a.where(corner.slowest),
                         exit_m=a.where(corner.exit), ends_m=a.where(corner.ends),
                         begins_kmh=a.trace.speed[corner.begins] * 3.6,
                         slowest_kmh=a.trace.speed[corner.slowest] * 3.6,
                         rows=corner_rows(a, b, corner, before, piece))
        elif piece["lost_s"] is not None:
            piece["rows"] = [_row("Time to the first corner", f"{piece['a_s']:.3f} s", f"{piece['b_s']:.3f} s",
                                  _seconds_against(piece["a_s"], piece["b_s"], "slower", "faster", 0.0005, 3))]
    return {"lap": lap_rows(a, b, a_ms, b_ms, about), "pieces": found, "length_m": a.last}
