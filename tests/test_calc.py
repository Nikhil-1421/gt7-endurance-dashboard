"""pace and prediction engine. the worked examples match docs/calculations.md."""

import random
from fractions import Fraction

import pytest

from gt7endurance.calc import pace as pace_calc
from gt7endurance.calc.pace import PaceLap, choose, eligible, summarise
from gt7endurance.calc.prediction import RaceState, predict, required_pace_ms
from gt7endurance.calc.scenarios import compare, improvement, pace_range

MIN = 60_000


def laps(*durations, kind="normal"):
    return [PaceLap(1, n + 1, d, kind) for n, d in enumerate(durations)]


# pace

def test_no_laps_gives_no_pace():
    summary = summarise([], 5)
    assert summary.eligible_laps == 0
    assert (summary.overall_ms, summary.rolling_ms, summary.last_ms, summary.fastest_ms) == (
        None, None, None, None)


def test_overall_rolling_fastest_slowest_and_last():
    summary = summarise(laps(92_000, 91_000, 90_000, 95_000, 90_500, 91_500), 3)
    assert summary.eligible_laps == 6
    assert summary.overall_ms == Fraction(550_000, 6)
    assert summary.rolling_ms == Fraction(277_000, 3)
    assert summary.rolling_laps == 3
    assert (summary.rolling_fastest_ms, summary.rolling_slowest_ms) == (90_500, 95_000)
    assert (summary.fastest_ms, summary.slowest_ms, summary.last_ms) == (90_000, 95_000, 91_500)


def test_averages_are_exact_not_rounded():
    summary = summarise(laps(91_000, 90_500, 91_250), 5)
    assert summary.overall_ms == Fraction(272_750, 3)
    assert summary.overall_ms != round(summary.overall_ms)


def test_rolling_window_larger_than_the_lap_count_uses_what_exists():
    summary = summarise(laps(91_000, 92_000), 5)
    assert (summary.rolling_ms, summary.rolling_laps) == (Fraction(91_500), 2)


def test_start_pit_excluded_and_untimed_laps_do_not_count_towards_pace():
    recorded = [
        PaceLap(1, 1, 83_900, kind="start"),
        PaceLap(1, 2, 91_000),
        PaceLap(1, 3, 152_000, kind="pit"),
        PaceLap(1, 4, None),
        PaceLap(1, 5, 118_000, excluded=True),
        PaceLap(1, 6, 90_000),
    ]
    assert [l.lap_number for l in eligible(recorded)] == [2, 6]
    summary = summarise(recorded, 5)
    assert summary.overall_ms == Fraction(90_500)
    assert (summary.fastest_ms, summary.slowest_ms) == (90_000, 91_000)


def test_laps_are_ordered_by_run_then_lap_number():
    recorded = [PaceLap(2, 1, 95_000), PaceLap(1, 7, 91_000), PaceLap(1, 6, 90_000)]
    assert summarise(recorded, 1).rolling_ms == Fraction(95_000)
    assert summarise(recorded, 2).rolling_ms == Fraction(93_000)


def test_rolling_window_must_be_positive():
    with pytest.raises(ValueError):
        summarise(laps(90_000), 0)


def test_pace_choices():
    summary = summarise(laps(92_000, 91_000, 90_000, 95_000), 2)
    assert choose(summary, pace_calc.ROLLING) == pace_calc.PaceChoice(Fraction(92_500), "rolling", 2)
    assert choose(summary, pace_calc.OVERALL) == pace_calc.PaceChoice(Fraction(92_000), "overall", 4)
    assert choose(summary, pace_calc.LAST) == pace_calc.PaceChoice(Fraction(95_000), "last", 1)
    assert choose(summary, pace_calc.MANUAL, manual_ms=135_000) == pace_calc.PaceChoice(
        Fraction(135_000), "manual", 0)


def test_expected_lap_time_is_used_only_when_there_are_no_laps_and_is_labelled():
    empty = summarise([], 5)
    assert choose(empty, expected_lap_ms=106_000) == pace_calc.PaceChoice(
        Fraction(106_000), "expected", 0)
    assert choose(empty).pace_ms is None

    with_laps = summarise(laps(91_000), 5)
    assert choose(with_laps, expected_lap_ms=106_000).source == "rolling"


def test_invalid_pace_choices_are_refused():
    summary = summarise(laps(91_000), 5)
    with pytest.raises(ValueError):
        choose(summary, "median")
    with pytest.raises(ValueError):
        choose(summary, pace_calc.MANUAL)
    with pytest.raises(ValueError):
        choose(summary, pace_calc.MANUAL, manual_ms=0)


# prediction: worked examples

def test_example_a_partial_lap_then_whole_laps():
    result = predict(RaceState(30 * MIN, completed_laps=40, current_lap_elapsed_ms=45_000), 135_000)
    assert result.additional_laps == 13
    assert result.projected_total_laps == 53
    assert result.current_lap_completes is True
    assert result.time_to_last_lap_ms == 1_710_000
    assert result.unused_ms == 90_000
    assert result.lap_in_progress_at_expiry is True
    # the lap running when the time is up is finished 45 s later and counts in a gt7 race
    assert (result.race_additional_laps, result.race_total_laps) == (14, 54)
    assert result.overrun_ms == 45_000


def test_example_b_one_five_minute_pit_stop():
    result = predict(RaceState(30 * MIN, 40, 45_000), 135_000, [5 * MIN])
    assert (result.additional_laps, result.unused_ms, result.pit_loss_ms) == (11, 60_000, 300_000)
    assert result.time_to_last_lap_ms == 90_000 + 10 * 135_000 + 300_000


def test_example_c_two_three_minute_pit_stops_ending_exactly_on_time():
    result = predict(RaceState(30 * MIN, 40, 45_000), 135_000, [3 * MIN, 3 * MIN])
    assert (result.additional_laps, result.unused_ms) == (11, 0)
    assert result.lap_in_progress_at_expiry is False
    assert (result.race_additional_laps, result.overrun_ms) == (11, None)
    assert result.time_to_last_lap_ms == 30 * MIN


def test_example_d_not_enough_time_to_finish_the_current_lap():
    result = predict(RaceState(60_000, 40, 45_000), 135_000)
    assert (result.additional_laps, result.projected_total_laps) == (0, 40)
    assert result.current_lap_completes is False
    assert result.lap_in_progress_at_expiry is True
    assert result.time_to_last_lap_ms is None
    assert (result.race_additional_laps, result.race_total_laps) == (1, 41)
    assert result.overrun_ms == 30_000


def test_example_e_required_pace_for_forty_more_laps():
    state = RaceState(90 * MIN, 12, 30_000)
    required = required_pace_ms(state, 40)
    assert required == Fraction(135_750)
    assert predict(state, required).additional_laps == 40
    assert predict(state, required + 1).additional_laps == 39


def test_example_f_three_seconds_a_lap_faster():
    result = improvement(RaceState(120 * MIN, 0, 0), 135_000, 3_000)
    assert (result.before.additional_laps, result.after.additional_laps) == (53, 54)
    assert result.laps_gained == 1
    assert result.time_saved_ms == 159_000


def test_example_g_a_fractional_pace_is_not_rounded():
    third = Fraction(100_000, 3)
    exact = predict(RaceState(100_000, 0, 0), third)
    assert (exact.additional_laps, exact.unused_ms) == (3, 0)
    assert predict(RaceState(100_000, 0, 0), 33_334).additional_laps == 2


# prediction: behaviour

def test_current_lap_is_counted_once():
    just_started = predict(RaceState(270_001, 5, 0), 135_000)
    nearly_done = predict(RaceState(270_001, 5, 134_999), 135_000)
    assert just_started.additional_laps == 2
    assert nearly_done.additional_laps == 3


def test_lap_ending_exactly_at_expiry_counts():
    assert predict(RaceState(135_000, 0, 0), 135_000).additional_laps == 1
    assert predict(RaceState(134_999, 0, 0), 135_000).additional_laps == 0


def test_after_the_time_is_up_only_the_lap_in_progress_remains():
    result = predict(RaceState(0, 60, 20_000), 135_000)
    assert (result.additional_laps, result.projected_total_laps) == (0, 60)
    assert result.lap_in_progress_at_expiry is True
    assert (result.race_additional_laps, result.race_total_laps) == (1, 61)
    assert result.overrun_ms == 115_000


def test_five_minute_race_from_the_ps5():
    """lap times and lap-completion times recorded in a real five-minute race.

    the race ran four laps: the fourth was completed 14.8 s after the time ran out.
    """
    duration = 300_000
    after_lap_2 = predict(RaceState(duration - 161_379, 2, 0), 85_340)
    assert (after_lap_2.additional_laps, after_lap_2.race_total_laps) == (1, 4)

    rolling = Fraction(85_340 + 78_929, 2)
    after_lap_3 = predict(RaceState(duration - 240_392, 3, 0), rolling)
    assert (after_lap_3.additional_laps, after_lap_3.race_total_laps) == (0, 4)
    # projected 22.5 s over; the driver went faster and it took 14.8 s
    assert after_lap_3.overrun_ms == rolling - 59_608


def test_overdue_current_lap_is_assumed_to_finish_now_and_says_so():
    result = predict(RaceState(300_000, 10, 150_000), 135_000)
    assert result.additional_laps == 1 + 2
    assert any("already longer" in a for a in result.assumptions)


def test_pit_stops_that_exceed_the_remaining_time_leave_no_laps():
    result = predict(RaceState(4 * MIN, 10, 0), 90_000, [5 * MIN])
    assert (result.additional_laps, result.unused_ms) == (0, 0)


def test_assumptions_are_stated():
    plain = predict(RaceState(30 * MIN, 0, 0), 135_000)
    with_pits = predict(RaceState(30 * MIN, 0, 0), 135_000, [60_000, 62_000])
    assert len(plain.assumptions) == 1
    assert any("2 planned pit stop(s) costing 122000 ms" in a for a in with_pits.assumptions)


@pytest.mark.parametrize("pace", [0, -1])
def test_pace_must_be_positive(pace):
    with pytest.raises(ValueError):
        predict(RaceState(1000, 0, 0), pace)


def test_invalid_inputs_are_refused():
    with pytest.raises(ValueError):
        RaceState(-1, 0, 0)
    with pytest.raises(ValueError):
        RaceState(1000, -1, 0)
    with pytest.raises(ValueError):
        RaceState(1000, 0, -5)
    with pytest.raises(ValueError):
        predict(RaceState(1000, 0, 0), 100, [-5])
    with pytest.raises(ValueError):
        required_pace_ms(RaceState(1000, 0, 0), 0)


def test_same_inputs_always_give_the_same_result():
    state = RaceState(7 * 3_600_000 + 123_457, 31, 61_003)
    pace = Fraction(272_750, 3)
    assert predict(state, pace, [61_000, 58_500]) == predict(state, pace, [61_000, 58_500])


def test_properties_hold_across_random_inputs():
    rng = random.Random(7)
    for _ in range(3000):
        remaining = rng.randrange(0, 8 * 3_600_000)
        pace = Fraction(rng.randrange(60_000, 600_000), rng.choice([1, 3, 7]))
        elapsed = rng.randrange(0, int(pace) + 20_000)
        pits = [rng.randrange(1, 400_000) for _ in range(rng.randrange(0, 3))]
        state = RaceState(remaining, rng.randrange(0, 300), elapsed)
        result = predict(state, pace, pits)

        assert result.projected_total_laps == state.completed_laps + result.additional_laps
        assert result.unused_ms >= 0
        assert result.race_additional_laps - result.additional_laps == (
            1 if result.lap_in_progress_at_expiry else 0)
        assert result.race_total_laps == state.completed_laps + result.race_additional_laps
        if result.overrun_ms is not None:
            assert result.lap_in_progress_at_expiry
            assert 0 < result.overrun_ms <= pace
        if result.current_lap_completes:
            assert (result.overrun_ms is not None) == result.lap_in_progress_at_expiry
        if result.current_lap_completes:
            # every millisecond is accounted for: laps + pit stops + what is left over
            assert result.time_to_last_lap_ms + result.unused_ms == remaining
            assert result.unused_ms < pace
        else:
            assert result.additional_laps == 0
        # slower laps or more pit time never produce more laps
        assert predict(state, pace + 1_000, pits).additional_laps <= result.additional_laps
        assert predict(state, pace, pits + [30_000]).additional_laps <= result.additional_laps
        # more time never produces fewer laps
        longer = RaceState(remaining + 60_000, state.completed_laps, elapsed)
        assert predict(longer, pace, pits).additional_laps >= result.additional_laps


def test_required_pace_agrees_with_predict_across_random_inputs():
    rng = random.Random(11)
    for _ in range(2000):
        state = RaceState(rng.randrange(600_000, 8 * 3_600_000), 0, rng.randrange(0, 120_000))
        target = rng.randrange(1, 200)
        pits = [rng.randrange(1, 200_000) for _ in range(rng.randrange(0, 3))]
        required = required_pace_ms(state, target, pits)
        if required is None:
            continue
        assert predict(state, required, pits).additional_laps >= target
        if required >= state.current_lap_elapsed_ms:
            assert predict(state, required + 1, pits).additional_laps < target


def test_required_pace_when_it_cannot_be_done():
    assert required_pace_ms(RaceState(60_000, 0, 0), 5, [120_000]) is None
    assert required_pace_ms(RaceState(0, 0, 0), 3) is None


def test_required_pace_when_the_current_lap_is_already_long():
    state = RaceState(100_000, 0, 500_000)
    required = required_pace_ms(state, 5)
    assert required == Fraction(25_000)
    assert predict(state, required).additional_laps == 5


# scenarios

def test_compare_named_paces():
    state = RaceState(30 * MIN, 40, 45_000)
    results = compare(state, {"2:12": 132_000, "2:15": 135_000, "2:18": 138_000})
    assert {name: r.additional_laps for name, r in results.items()} == {
        "2:12": 13, "2:15": 13, "2:18": 13}
    longer = compare(RaceState(120 * MIN, 0, 0), {"2:12": 132_000, "2:15": 135_000, "2:18": 138_000})
    assert [r.additional_laps for r in longer.values()] == [54, 53, 52]


def test_pace_range_gives_fewest_then_most():
    fewest, most = pace_range(RaceState(120 * MIN, 0, 0), 132_000, 138_000)
    assert (fewest.additional_laps, most.additional_laps) == (52, 54)
    with pytest.raises(ValueError):
        pace_range(RaceState(120 * MIN, 0, 0), 138_000, 132_000)


def test_improvement_must_be_sensible():
    state = RaceState(30 * MIN, 0, 0)
    for faster_by in (0, -1_000, 135_000):
        with pytest.raises(ValueError):
            improvement(state, 135_000, faster_by)
