"""stint delta: whether lap time is being lost as a stint on one set of tyres goes on.

each lap's sector times are set against the same sectors earlier in the
stint: the second lap against the first, and later laps against the average
of up to WINDOW laps before them. a sector that a pit stop or an excursion
off the line touched is neither compared nor used as a measure for others.
"""

from dataclasses import dataclass
from fractions import Fraction

WINDOW = 3
# a sector within this share of its reference is "the same"; a whole lap gets a tighter band
SECTOR_BAND = Fraction(5, 1000)
LAP_BAND = Fraction(3, 1000)
# laps in a row that lose time before the stint is said to be fading
FADE_LAPS = 3
# or the average of the last three clean laps this far off the stint's best three
FADE_DROP = Fraction(8, 1000)

GAINED, SAME, LOST = "gained", "same", "lost"
FIRST = "first"


@dataclass(frozen=True)
class StintLap:
    lap_number: int
    # sector times in ms; None where a sector was not timed
    sectors: tuple[int | None, ...]
    # why a sector is left out, "" when it counts: "pit", "off", "start", "left out", "untimed"
    left_out: tuple[str, ...]


@dataclass(frozen=True)
class SectorDelta:
    ms: int | None
    reference_ms: Fraction | None
    delta_ms: Fraction | None
    # gained, same, lost, first (nothing to compare with yet), or the reason it is left out
    verdict: str


@dataclass(frozen=True)
class LapDelta:
    lap_number: int
    stint_lap: int
    sectors: tuple[SectorDelta, ...]
    # over the sectors that could be compared
    delta_ms: Fraction | None
    compared: int
    verdict: str | None


@dataclass(frozen=True)
class StintDelta:
    laps: tuple[LapDelta, ...]
    # the stint lap from which time has been lost lap after lap, or the pace has sat off its best
    fading_since: int | None
    # why: "laps" for laps in a row losing time, "drop" for the average off the best
    fading_by: str | None
    # last three clean laps against the best three in a row, as a share of the best
    drop: Fraction | None


def _verdict(delta: Fraction, reference: Fraction, band: Fraction) -> str:
    if delta > reference * band:
        return LOST
    if delta < -reference * band:
        return GAINED
    return SAME


def stint_delta(laps: list[StintLap]) -> StintDelta:
    """compare each lap of one stint, in order, with the laps before it."""
    history: list[list[int]] = []
    out = []
    for stint_lap, lap in enumerate(laps, start=1):
        if len(history) < len(lap.sectors):
            history.extend([] for _ in range(len(lap.sectors) - len(history)))
        cells, total, against, compared = [], Fraction(0), Fraction(0), 0
        for index, (ms, reason) in enumerate(zip(lap.sectors, lap.left_out)):
            if ms is None or reason:
                cells.append(SectorDelta(ms, None, None, reason or "untimed"))
                continue
            before = history[index][-WINDOW:]
            if not before:
                cells.append(SectorDelta(ms, None, None, FIRST))
            else:
                reference = Fraction(sum(before), len(before))
                delta = ms - reference
                cells.append(SectorDelta(ms, reference, delta,
                                         _verdict(delta, reference, SECTOR_BAND)))
                total, against, compared = total + delta, against + reference, compared + 1
            history[index].append(ms)
        out.append(LapDelta(lap.lap_number, stint_lap, tuple(cells),
                            total if compared else None, compared,
                            _verdict(total, against, LAP_BAND) if compared else None))

    by_laps = _losing_run(out)
    by_drop, drop = _drop(laps)
    since = min((s for s in (by_laps, by_drop) if s is not None), default=None)
    by = None if since is None else ("laps" if since == by_laps else "drop")
    return StintDelta(tuple(out), since, by, drop)


def _losing_run(laps: list[LapDelta]) -> int | None:
    """the first lap of a run of losing laps that reaches the end of the stint so far."""
    judged = [lap for lap in laps if lap.verdict is not None]
    run = []
    for lap in reversed(judged):
        if lap.verdict != LOST:
            break
        run.append(lap)
    return run[-1].stint_lap if len(run) >= FADE_LAPS else None


def _drop(laps: list[StintLap]) -> tuple[int | None, Fraction | None]:
    """where the three-lap average went off the stint's best and stayed there.

    only laps with every sector counting are used, so a pit lap or a lap with
    an excursion neither sets the best nor looks like a fade.
    """
    clean = [(stint_lap, sum(lap.sectors)) for stint_lap, lap in enumerate(laps, start=1)
             if lap.sectors and all(ms is not None and not reason
                                    for ms, reason in zip(lap.sectors, lap.left_out))]
    if len(clean) <= WINDOW:
        return None, None
    windows = [(clean[i + WINDOW - 1][0], Fraction(sum(ms for _, ms in clean[i:i + WINDOW]), WINDOW))
               for i in range(len(clean) - WINDOW + 1)]
    since, best = None, windows[0][1]
    for stint_lap, average in windows:
        best = min(best, average)
        if average - best > best * FADE_DROP:
            since = since or stint_lap
        else:
            since = None
    return since, (windows[-1][1] - best) / best


def suggested_life(done: int, entered: int | None, fading_since: int | None,
                   earlier_fades: tuple[int, ...] = ()) -> tuple[int, str] | None:
    """a stint length to suggest for the compound, with the reason; None when there is none.

    done is the laps completed on the set now fitted. a fade seen on this set
    says the laps before it were the useful ones. with no fade seen by the
    entered length, the set is good for longer. before either, a fade on an
    earlier set of the same compound is the guide.
    """
    if fading_since is not None:
        suggestion, why = max(1, fading_since - 1), "fading"
    elif entered is not None and done >= entered:
        suggestion, why = done + 2, "no fade yet"
    elif earlier_fades:
        suggestion, why = max(1, earlier_fades[-1] - 1), "earlier set"
    else:
        return None
    return None if suggestion == entered else (suggestion, why)
