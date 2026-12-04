"""how many more laps there are to go: in the time remaining, or of a set number.

pure functions on integers and exact fractions; the same inputs always give
the same outputs. the method and worked examples are in docs/calculations.md.

two counts are given. additional_laps are the laps completed before the time
runs out. a gt7 timed race does not stop there: the lap in progress when the
time runs out is driven to the line and counts, so race_additional_laps adds
that lap. a tracked five-minute race confirmed it (docs/telemetry-protocol.md).

a race of a set number of laps is the other way round (predict_laps): the laps
left are known and the time they will take is the projection.

terms:
  remaining_ms            session time left; the configured duration is the limit
  current_lap_elapsed_ms  time already spent on the lap in progress
  pace_ms                 lap time assumed for the lap in progress and every later lap
  pit loss                extra time a lap with a pit stop takes over a normal lap
"""

from dataclasses import dataclass
from fractions import Fraction
from math import floor


@dataclass(frozen=True)
class RaceState:
    remaining_ms: int
    completed_laps: int
    current_lap_elapsed_ms: int = 0

    def __post_init__(self):
        if self.remaining_ms < 0 or self.completed_laps < 0 or self.current_lap_elapsed_ms < 0:
            raise ValueError("race state values cannot be negative")


@dataclass(frozen=True)
class Prediction:
    # None only in a lap race with no pace yet: the laps to go are known without one
    pace_ms: Fraction | None
    completed_laps: int
    additional_laps: int
    projected_total_laps: int
    current_lap_completes: bool
    lap_in_progress_at_expiry: bool
    race_additional_laps: int
    race_total_laps: int
    overrun_ms: Fraction | None
    time_to_last_lap_ms: Fraction | None
    unused_ms: Fraction
    pit_loss_ms: int
    assumptions: tuple[str, ...]


def predict(state: RaceState, pace_ms, planned_pit_losses_ms=()) -> Prediction:
    """laps that will be completed before the remaining time runs out.

    a lap that ends exactly as the time expires counts as completed.
    """
    pace = Fraction(pace_ms)
    if pace <= 0:
        raise ValueError("pace must be a positive lap time")
    pit_losses = tuple(planned_pit_losses_ms)
    if any(loss < 0 for loss in pit_losses):
        raise ValueError("pit losses cannot be negative")

    assumptions = ["the lap in progress and every later lap take the projected pace"]
    pit_total = sum(pit_losses)
    if pit_losses:
        assumptions.append(
            f"{len(pit_losses)} planned pit stop(s) costing {pit_total} ms in total "
            "all happen before the end")

    available = state.remaining_ms - pit_total
    to_finish_current = pace - state.current_lap_elapsed_ms
    if to_finish_current < 0:
        to_finish_current = Fraction(0)
        assumptions.append(
            "the lap in progress is already longer than the projected pace; "
            "it is assumed to finish now")

    if available < to_finish_current:
        # the lap in progress is the one that will be running when the time is up
        return Prediction(
            pace_ms=pace,
            completed_laps=state.completed_laps,
            additional_laps=0,
            projected_total_laps=state.completed_laps,
            current_lap_completes=False,
            lap_in_progress_at_expiry=True,
            race_additional_laps=1,
            race_total_laps=state.completed_laps + 1,
            # with pit stops still planned, when this lap ends depends on when they are taken
            overrun_ms=to_finish_current - available if not pit_losses else None,
            time_to_last_lap_ms=None,
            unused_ms=Fraction(max(available, 0)),
            pit_loss_ms=pit_total,
            assumptions=tuple(assumptions),
        )

    after_current = available - to_finish_current
    later_laps = floor(after_current / pace)
    unused = after_current - later_laps * pace
    additional = 1 + later_laps
    final_lap = 1 if unused > 0 else 0
    return Prediction(
        pace_ms=pace,
        completed_laps=state.completed_laps,
        additional_laps=additional,
        projected_total_laps=state.completed_laps + additional,
        current_lap_completes=True,
        lap_in_progress_at_expiry=unused > 0,
        race_additional_laps=additional + final_lap,
        race_total_laps=state.completed_laps + additional + final_lap,
        overrun_ms=pace - unused if final_lap else None,
        time_to_last_lap_ms=to_finish_current + later_laps * pace + pit_total,
        unused_ms=unused,
        pit_loss_ms=pit_total,
        assumptions=tuple(assumptions),
    )


def predict_laps(completed_laps: int, race_laps: int, pace_ms=None,
                 current_lap_elapsed_ms: int | None = None, planned_pit_losses_ms=()) -> Prediction:
    """a race of a set number of laps: the laps left are known, the time to the flag projected.

    the laps to go do not depend on pace, so they are given even when no pace
    is known; the time to the flag is then left out, as it is when the time
    already spent on the lap in progress is not known.
    """
    if completed_laps < 0 or race_laps < 1:
        raise ValueError("a race has at least one lap, and laps completed cannot be negative")
    pace = None if pace_ms is None else Fraction(pace_ms)
    if pace is not None and pace <= 0:
        raise ValueError("pace must be a positive lap time")
    pit_losses = tuple(planned_pit_losses_ms)
    if any(loss < 0 for loss in pit_losses):
        raise ValueError("pit losses cannot be negative")
    left = max(race_laps - completed_laps, 0)
    pit_total = sum(pit_losses)

    assumptions = [f"the race is {race_laps} laps, as the game or the driver said"]
    to_flag = None
    if left and pace is not None and current_lap_elapsed_ms is not None:
        assumptions.append("the lap in progress and every later lap take the projected pace")
        to_finish_current = pace - current_lap_elapsed_ms
        if to_finish_current < 0:
            to_finish_current = Fraction(0)
            assumptions.append(
                "the lap in progress is already longer than the projected pace; "
                "it is assumed to finish now")
        to_flag = to_finish_current + (left - 1) * pace + pit_total
        if pit_losses:
            assumptions.append(
                f"{len(pit_losses)} planned pit stop(s) costing {pit_total} ms in total "
                "all happen before the end")
    return Prediction(
        pace_ms=pace,
        completed_laps=completed_laps,
        additional_laps=left,
        projected_total_laps=completed_laps + left,
        current_lap_completes=left > 0,
        lap_in_progress_at_expiry=False,
        race_additional_laps=left,
        race_total_laps=completed_laps + left,
        overrun_ms=None,
        time_to_last_lap_ms=to_flag,
        unused_ms=Fraction(0),
        pit_loss_ms=pit_total,
        assumptions=tuple(assumptions),
    )


def required_pace_ms(state: RaceState, additional_laps: int, planned_pit_losses_ms=()) -> Fraction | None:
    """the slowest constant lap time that still completes `additional_laps` more laps.

    returns None when no pace can do it.
    """
    if additional_laps < 1:
        raise ValueError("target must be at least one more lap")
    available = state.remaining_ms - sum(planned_pit_losses_ms)
    if available < 0:
        return None
    elapsed = state.current_lap_elapsed_ms

    # completing n laps needs n * pace - elapsed <= available, while pace >= elapsed
    pace = Fraction(available + elapsed, additional_laps)
    if pace >= elapsed:
        return pace if pace > 0 else None
    # the lap in progress is already longer than that pace, so it counts as finishing now
    if additional_laps == 1:
        return Fraction(elapsed)
    pace = Fraction(available, additional_laps - 1)
    return pace if pace > 0 else None
