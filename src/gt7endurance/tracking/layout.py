"""a whole lap placed on a layout whose own sectors are known.

gt7 sends no course id. a few seconds of driving can lie on more than one
layout, but a whole lap narrows it down: every part of the lap follows the
layout's line, the right way round, and goes all the way round it. a lap of
a short layout covers only part of the long one it sits inside, and a lap of
the long one leaves the short one's line.

lap length is not used. the first lap of a race begins on the grid, behind
the line, and is longer than a lap by however far back the car started.
"""

from dataclasses import dataclass

from gt7endurance.sectors.map import MATCH_OFFSET_M, SectorMap, Track

# about this many packets of the lap are looked at when deciding which layout it is on
LOOKED_AT = 1500
PROBES = 40
# the share of the lap that has to lie on the layout's line, and of the line the lap has to cover
ON_LINE = 0.98
COVERED = 0.97
FORWARD = 0.9
BINS = 100
# two layouts this close in how well they fit cannot be told apart from the path
TIE_M = 2.0
# packets between looks while searching for where a sector boundary was crossed
COARSE = 12


@dataclass(frozen=True)
class Fit:
    layout: Track
    offset_m: float


def fit(layout: Track, points: list) -> Fit | None:
    """how well a whole lap lies on one layout; None when it is not a lap of it."""
    # most layouts are nowhere near: two places off the line settle it without the rest
    missed = 0
    for point in points[::max(1, len(points) // PROBES)]:
        missed += layout.locate(*point) is None
        if missed > 1:
            return None
    looked_at = points[::max(1, len(points) // LOOKED_AT)]
    offsets, seen, hint, before, steps, forward = [], set(), None, None, 0, 0
    for point in looked_at:
        position = layout.locate(*point, hint)
        if position is None:
            hint = before = None
            continue
        hint = position.index
        offsets.append(position.offset_m)
        seen.add(min(int(position.frac * BINS), BINS - 1))
        if before is not None and position.dist_m != before:
            steps += 1
            forward += (position.dist_m - before) % layout.length_m < layout.length_m / 2
        before = position.dist_m
    if len(offsets) < ON_LINE * len(looked_at) or not steps:
        return None
    mean = sum(offsets) / len(offsets)
    if mean > MATCH_OFFSET_M or forward < FORWARD * steps or len(seen) < COVERED * BINS:
        return None
    return Fit(layout, mean)


def fits(sector_map: SectorMap, points: list) -> list[Fit]:
    """the calibrated layouts this lap could be a lap of, best first.

    more than one when the path alone cannot tell them apart; the first is
    then no better a guess than the others.
    """
    if len(points) < 4 * BINS:
        return []
    found = sorted(filter(None, (fit(layout, points) for layout in sector_map)),
                   key=lambda item: item.offset_m)
    return [item for item in found if item.offset_m - found[0].offset_m <= TIE_M]


def crossings(layout: Track, points: list) -> tuple[float, ...]:
    """where on the lap each of the layout's sector boundaries was crossed.

    positions in the list of points, which need not be whole: a boundary lies
    between two packets. empty when the boundaries were not all crossed, in
    order.
    """
    bounds = layout.splits_m[:-1]

    def crossed(first: int, last: int, step: int, hint: int | None, boundary: float):
        """the two looks either side of a boundary: (index, hint, distance) of each, or None."""
        before = None
        for index in range(first, last, step):
            position = layout.locate(*points[index], hint)
            if position is None:
                hint = before = None
                continue
            hint = position.index
            here = (index, hint, position.dist_m)
            if before is not None and before[2] < boundary <= here[2] \
                    and here[2] - before[2] < layout.length_m / 2:
                return before, here
            before = here
        return None

    found, start, hint = [], 0, None
    for boundary in bounds:
        # every few packets until the boundary lies between two looks, then packet by packet
        wide = crossed(start, len(points), COARSE, hint, boundary)
        if wide is None:
            return ()
        near = crossed(wide[0][0], min(wide[1][0] + 1, len(points)), 1, wide[0][1], boundary)
        if near is None:
            return ()
        (index, hint, before), (_, _, after) = near
        found.append(index + (boundary - before) / (after - before))
        start = index
    return tuple(found)
