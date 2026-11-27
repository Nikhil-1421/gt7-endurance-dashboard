"""what-if questions for the pace calculator, built on predict()."""

from dataclasses import dataclass
from fractions import Fraction

from .prediction import Prediction, RaceState, predict


@dataclass(frozen=True)
class Improvement:
    before: Prediction
    after: Prediction
    laps_gained: int
    time_saved_ms: Fraction


def compare(state: RaceState, paces_ms: dict, planned_pit_losses_ms=()) -> dict[str, Prediction]:
    """the same race state projected at several named paces."""
    return {name: predict(state, pace, planned_pit_losses_ms) for name, pace in paces_ms.items()}


def improvement(state: RaceState, pace_ms, faster_by_ms: int, planned_pit_losses_ms=()) -> Improvement:
    """effect of lapping `faster_by_ms` quicker for the rest of the session.

    time_saved_ms is the saving over the laps that the current pace would complete.
    """
    pace = Fraction(pace_ms)
    if not 0 < faster_by_ms < pace:
        raise ValueError("the improvement must be positive and smaller than the pace")
    before = predict(state, pace, planned_pit_losses_ms)
    after = predict(state, pace - faster_by_ms, planned_pit_losses_ms)
    return Improvement(
        before=before,
        after=after,
        laps_gained=after.additional_laps - before.additional_laps,
        time_saved_ms=Fraction(faster_by_ms) * before.additional_laps,
    )


def pace_range(state: RaceState, fastest_ms, slowest_ms, planned_pit_losses_ms=()) -> tuple[Prediction, Prediction]:
    """(fewest laps, most laps) when pace could be anywhere between two lap times."""
    if fastest_ms > slowest_ms:
        raise ValueError("fastest lap time must not exceed the slowest")
    return (predict(state, slowest_ms, planned_pit_losses_ms),
            predict(state, fastest_ms, planned_pit_losses_ms))
