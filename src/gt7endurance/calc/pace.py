"""pace figures from recorded laps.

pure functions. averages are exact fractions of a millisecond; nothing is
rounded here. only laps that are normal, timed and not excluded count
towards pace, so start laps, pit laps and laps with a missing time never
distort it.
"""

from dataclasses import dataclass
from fractions import Fraction

NORMAL = "normal"

ROLLING = "rolling"
OVERALL = "overall"
LAST = "last"
MANUAL = "manual"
EXPECTED = "expected"


@dataclass(frozen=True)
class PaceLap:
    run: int
    lap_number: int
    duration_ms: int | None
    kind: str = NORMAL
    excluded: bool = False
    # counts towards the averages and is not to be the fastest: a lap that left the road
    barred: bool = False


@dataclass(frozen=True)
class PaceSummary:
    eligible_laps: int
    overall_ms: Fraction | None
    rolling_ms: Fraction | None
    rolling_laps: int
    rolling_fastest_ms: int | None
    rolling_slowest_ms: int | None
    last_ms: int | None
    fastest_ms: int | None
    slowest_ms: int | None


@dataclass(frozen=True)
class PaceChoice:
    pace_ms: Fraction | None
    source: str
    laps_used: int


def eligible(laps) -> list[PaceLap]:
    counted = [l for l in laps if l.duration_ms is not None and l.kind == NORMAL and not l.excluded]
    return sorted(counted, key=lambda l: (l.run, l.lap_number))


def fastest(laps) -> int | None:
    """the best of the laps that count and may be the best."""
    return min((l.duration_ms for l in eligible(laps) if not l.barred), default=None)


def summarise(laps, rolling_window: int) -> PaceSummary:
    if rolling_window < 1:
        raise ValueError("rolling window must be at least 1 lap")
    laps = eligible(laps)
    times = [l.duration_ms for l in laps]
    if not times:
        return PaceSummary(0, None, None, 0, None, None, None, None, None)
    recent = times[-rolling_window:]
    return PaceSummary(
        eligible_laps=len(times),
        overall_ms=Fraction(sum(times), len(times)),
        rolling_ms=Fraction(sum(recent), len(recent)),
        rolling_laps=len(recent),
        rolling_fastest_ms=min(recent),
        rolling_slowest_ms=max(recent),
        last_ms=times[-1],
        fastest_ms=fastest(laps),
        slowest_ms=max(times),
    )


def choose(summary: PaceSummary, mode: str = ROLLING, expected_lap_ms: int | None = None,
           manual_ms: int | None = None) -> PaceChoice:
    """the lap time to project with. falls back to the configured expected lap
    time only when there is no recorded lap to use, and says so in `source`."""
    if mode == MANUAL:
        if manual_ms is None or manual_ms <= 0:
            raise ValueError("a manual pace must be a positive lap time")
        return PaceChoice(Fraction(manual_ms), MANUAL, 0)
    if mode not in (ROLLING, OVERALL, LAST):
        raise ValueError(f"unknown pace mode: {mode}")

    if summary.eligible_laps == 0:
        if expected_lap_ms is None:
            return PaceChoice(None, EXPECTED, 0)
        return PaceChoice(Fraction(expected_lap_ms), EXPECTED, 0)
    if mode == ROLLING:
        return PaceChoice(summary.rolling_ms, ROLLING, summary.rolling_laps)
    if mode == OVERALL:
        return PaceChoice(summary.overall_ms, OVERALL, summary.eligible_laps)
    return PaceChoice(Fraction(summary.last_ms), LAST, 1)
