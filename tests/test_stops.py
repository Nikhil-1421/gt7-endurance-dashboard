from fractions import Fraction

import pytest

from gt7endurance.calc.pace import PaceLap
from gt7endurance.calc.stops import (
    FuelLap, fuel_range, fuel_use, next_stop, race_fuel, set_pace, stop_loss, tyre_range,
)


def laps(*levels, start=1, run=1):
    return [FuelLap(run, start + i, level) for i, level in enumerate(levels)]


# fuel use

def test_use_is_the_drop_in_level_from_one_lap_to_the_next():
    use = fuel_use(laps(98.0, 96.0, 94.1, 92.0), window=5)
    assert use.per_lap == pytest.approx(2.0)
    assert (use.laps_used, use.lowest, use.highest) == (3, pytest.approx(1.9), pytest.approx(2.1))
    assert use.refuelled_on == ()


def test_only_the_most_recent_laps_are_averaged():
    use = fuel_use(laps(100.0, 97.0, 94.0, 92.0, 90.0), window=2)
    assert (use.per_lap, use.laps_used) == (pytest.approx(2.0), 2)


def test_a_lap_on_which_the_car_was_refuelled_is_left_out_and_noted():
    use = fuel_use(laps(60.0, 58.0, 99.0, 97.0), window=5)
    assert use.per_lap == pytest.approx(2.0) and use.laps_used == 2
    assert use.refuelled_on == ((1, 3),)


def test_pit_start_and_excluded_laps_are_left_out():
    recorded = [
        FuelLap(1, 1, 98.5, kind="start"),
        FuelLap(1, 2, 96.5),
        FuelLap(1, 3, 95.2, kind="pit"),
        FuelLap(1, 4, 93.2),
        FuelLap(1, 5, 90.0, excluded=True),
        FuelLap(1, 6, 88.0),
    ]
    use = fuel_use(recorded, window=5)
    assert use.per_lap == pytest.approx(2.0) and use.laps_used == 3


def test_missing_levels_gaps_and_new_runs_are_not_bridged():
    recorded = [FuelLap(1, 1, 98.0), FuelLap(1, 2, None), FuelLap(1, 3, 94.0),
                FuelLap(1, 5, 90.0), FuelLap(2, 1, 99.0), FuelLap(2, 2, 97.5)]
    use = fuel_use(recorded, window=5)
    assert use.per_lap == pytest.approx(1.5) and use.laps_used == 1


def test_no_use_means_no_figure():
    assert fuel_use(laps(100.0, 100.0, 100.0), window=5).per_lap is None
    assert fuel_use(laps(100.0), window=5).per_lap is None
    assert fuel_use([], window=5).laps_used == 0


# fuel range

def test_fuel_range_example_h():
    # 21 l in the tank at 2 l a lap, 30% of lap 40 driven, 12 laps to go counting lap 40
    fuel = fuel_range(21.0, 100.0, 2.0, lap_in_progress=40, lap_fraction=0.3, laps_to_go=12)
    assert fuel.laps_in_tank == pytest.approx(10.5)
    # 0.7 of a lap finishes lap 40, leaving 9.8 laps: laps 41 to 49
    assert fuel.last_lap == 49
    # 11.7 laps of driving left
    assert fuel.needed_to_flag == pytest.approx(23.4)
    assert fuel.short_by == pytest.approx(2.4)
    assert fuel.stops == 1


def test_fuel_to_the_flag_without_stopping_and_for_one_lap_more():
    fuel = fuel_range(21.0, 100.0, 2.0, lap_in_progress=40, lap_fraction=0.3, laps_to_go=12)
    # 21 l over the 11.7 laps left
    assert fuel.target_per_lap == pytest.approx(21 / 11.7)
    assert fuel.needed_one_more == pytest.approx(25.4)
    # nothing is known about the flag without a projection
    unknown = fuel_range(21.0, 100.0, 2.0, lap_in_progress=40, lap_fraction=0.3, laps_to_go=None)
    assert (unknown.target_per_lap, unknown.needed_one_more) == (None, None)
    # on the last lap with all of it driven there is nothing left to share the fuel over
    done = fuel_range(5.0, 100.0, 2.0, lap_in_progress=40, lap_fraction=1.0, laps_to_go=1)
    assert done.target_per_lap is None and done.needed_to_flag == 0.0


def test_enough_fuel_to_the_flag_needs_no_stop():
    fuel = fuel_range(30.0, 100.0, 2.0, lap_in_progress=40, lap_fraction=0.3, laps_to_go=12)
    assert (fuel.short_by, fuel.stops) == (0.0, 0)
    assert fuel.last_lap == 54


def test_more_than_one_tank_short():
    fuel = fuel_range(10.0, 60.0, 3.0, lap_in_progress=1, lap_fraction=0.0, laps_to_go=50)
    assert fuel.needed_to_flag == pytest.approx(150.0)
    assert (fuel.short_by, fuel.stops) == (pytest.approx(140.0), 3)


def test_unknown_position_on_the_lap_assumes_all_of_it_is_still_to_drive():
    known = fuel_range(5.0, 100.0, 2.0, 40, 0.6, None)
    unknown = fuel_range(5.0, 100.0, 2.0, 40, None, None)
    # 2.5 laps of fuel: with 0.4 of the lap left it reaches the end of lap 42, otherwise lap 41
    assert (known.last_lap, unknown.last_lap) == (42, 41)
    assert unknown.needed_to_flag is None and unknown.stops is None


def test_not_enough_to_finish_the_lap_in_progress():
    fuel = fuel_range(0.5, 100.0, 2.0, 40, 0.2, 3)
    assert fuel.last_lap == 39


def test_no_fuel_figure_without_a_use_per_lap():
    assert fuel_range(50.0, 100.0, None, 10, 0.5, 20) is None
    assert fuel_range(50.0, 100.0, 0.0, 10, 0.5, 20) is None


# pace on a set

def test_pace_on_a_set_example_i():
    # laps 31 to 36 on one set
    pace = set_pace([(31, 75_000), (32, 74_400), (33, 74_500), (34, 74_600), (35, 75_100),
                     (36, 75_400)])
    assert pace.best_ms == Fraction(74_400 + 74_500 + 74_600, 3) == 74_500
    assert pace.recent_ms == Fraction(74_600 + 75_100 + 75_400, 3)
    assert pace.drop_ms == Fraction(1_600, 3)
    # sum of (lap - 33.5)(time - 74833.33) is 2100; sum of (lap - 33.5) squared is 17.5
    assert pace.trend_ms_per_lap == 120


def test_nothing_is_said_about_a_set_until_it_has_four_counted_laps():
    pace = set_pace([(5, 75_000), (6, 74_000), (7, 74_500)])
    assert (pace.best_ms, pace.drop_ms, pace.trend_ms_per_lap, pace.laps) == (None, None, None, 3)
    assert set_pace([]).laps == 0


def test_a_set_still_getting_quicker_has_no_drop():
    pace = set_pace([(2, 76_000), (3, 75_500), (4, 75_000), (5, 74_500)])
    assert pace.drop_ms == 0 and pace.trend_ms_per_lap == -500


def test_laps_left_out_of_pace_leave_gaps_that_the_trend_respects():
    pace = set_pace([(10, 74_000), (11, 74_100), (14, 74_400), (15, 74_500)])
    assert pace.trend_ms_per_lap == 100


# tyre life

def test_tyre_range_example_j():
    # fitted from lap 31 for 22 laps: laps 31 to 52. on lap 40, race ends on lap 96
    tyres = tyre_range(from_lap=31, life_laps=22, lap_in_progress=40, final_lap=96)
    assert (tyres.last_lap, tyres.laps_after_this) == (52, 12)
    # 44 laps remain after lap 52: two more sets of 22
    assert tyres.stops == 2


def test_a_set_that_reaches_the_flag_needs_no_change():
    assert tyre_range(80, 22, 85, 96).stops == 0
    assert tyre_range(75, 22, 85, 96).stops == 0
    assert tyre_range(74, 22, 85, 96).stops == 1


def test_a_set_past_its_life():
    tyres = tyre_range(31, 10, 43, None)
    assert (tyres.last_lap, tyres.laps_after_this, tyres.stops) == (40, -3, None)


# next stop

def test_the_earlier_limit_decides_the_next_stop():
    assert next_stop(49, 52, 96) == next_stop(49, None, 96)
    stop = next_stop(49, 52, 96)
    assert (stop.by_lap, stop.reason) == (49, "fuel")
    stop = next_stop(60, 52, 96)
    assert (stop.by_lap, stop.reason) == (52, "tyres")
    assert next_stop(52, 52, 96).reason == "fuel and tyres"


def test_no_stop_when_both_reach_the_flag():
    assert next_stop(96, 97, 96) is None
    assert next_stop(None, None, 96) is None
    assert next_stop(120, None, 96) is None
    assert next_stop(95, 120, 96).reason == "fuel"


def test_limits_are_reported_when_the_final_lap_is_unknown():
    assert next_stop(49, None, None).by_lap == 49


# time lost at a stop

def test_stop_loss_example_k_is_the_le_mans_stop():
    # laps 2 to 7 of the race. the stop touched laps 3 and 4; lap 1 was the start lap
    recorded = [
        PaceLap(1, 1, 250_737, kind="start"),
        PaceLap(1, 2, 251_008),
        PaceLap(1, 3, 271_132, kind="pit"),
        PaceLap(1, 4, 269_975, kind="pit"),
        PaceLap(1, 5, 253_417),
        PaceLap(1, 6, 252_309),
        PaceLap(1, 7, 254_318),
        PaceLap(1, 8, 253_492),
    ]
    # 541,107 for the two laps, less 251,008 before and the 253,348 average of the three after
    assert stop_loss(recorded, 1, 4) == 541_107 - 251_008 - Fraction(760_044, 3) == 36_751


def test_stop_loss_before_there_are_laps_after_it():
    recorded = [PaceLap(1, 2, 251_008), PaceLap(1, 3, 271_132, kind="pit"),
                PaceLap(1, 4, 269_975, kind="pit")]
    assert stop_loss(recorded, 1, 4) == 541_107 - 2 * 251_008
    assert stop_loss(recorded[:2], 1, 4) is None


def test_stop_loss_with_laps_only_after_it():
    recorded = [PaceLap(1, 1, 95_000, kind="start"), PaceLap(1, 2, 99_000, kind="pit"),
                PaceLap(1, 3, 84_000), PaceLap(1, 4, 86_000)]
    assert stop_loss(recorded, 1, 2) == 194_000 - 2 * 85_000


def test_stop_loss_needs_both_laps_timed_and_a_normal_lap_somewhere():
    assert stop_loss([PaceLap(1, 3, None, kind="pit"), PaceLap(1, 4, 90_000, kind="pit"),
                      PaceLap(1, 5, 84_000)], 1, 4) is None
    assert stop_loss([PaceLap(1, 3, 99_000, kind="pit"), PaceLap(1, 4, 90_000, kind="pit")],
                     1, 4) is None
    # laps of another run of the game session are not a measure
    assert stop_loss([PaceLap(1, 3, 99_000, kind="pit"), PaceLap(1, 4, 90_000, kind="pit"),
                      PaceLap(2, 5, 84_000)], 1, 4) is None


def test_stop_loss_uses_at_most_three_laps_each_side():
    recorded = [PaceLap(1, n, 80_000) for n in (1, 2)] + [PaceLap(1, n, 84_000) for n in (3, 4, 5)]
    recorded += [PaceLap(1, 6, 100_000, kind="pit"), PaceLap(1, 7, 96_000, kind="pit")]
    recorded += [PaceLap(1, n, 82_000) for n in (8, 9, 10)] + [PaceLap(1, 11, 70_000)]
    assert stop_loss(recorded, 1, 7) == 196_000 - 84_000 - 82_000


def test_stops_the_rules_still_demand_set_a_last_lap_to_come_in():
    # two stops owed, flag on lap 96: the first must end lap 94 at the latest
    stop = next_stop(None, None, 96, rule_stops=2)
    assert (stop.by_lap, stop.reason) == (94, "the race rules")
    assert next_stop(120, None, 96, rule_stops=1).by_lap == 95
    # fuel runs out first
    assert next_stop(49, None, 96, rule_stops=2).reason == "fuel"
    assert next_stop(94, 94, 96, rule_stops=2).reason == "fuel and tyres and the race rules"
    # nothing can be said about the rules without a final lap
    assert next_stop(None, None, None, rule_stops=2) is None
    assert next_stop(None, None, 96, rule_stops=0) is None


def test_a_race_of_so_many_laps_takes_that_many_laps_of_fuel():
    worked = race_fuel(75_000, 2.5, race_laps=20)
    assert (worked.laps, worked.fuel) == (20, 50.0)
    # nothing about a lap more: the laps are the race
    assert worked.fuel_one_more is None and worked.one_more_under_ms is None


def test_a_timed_race_is_every_lap_begun_before_the_time_is_up():
    # ten minutes at 1:15: eight laps are done on the stroke, and no ninth is begun
    on_the_stroke = race_fuel(75_000, 2.5, race_ms=600_000)
    assert (on_the_stroke.laps, on_the_stroke.fuel) == (8, 20.0)
    # a thousandth quicker and the ninth is begun with time on the clock
    assert race_fuel(74_999, 2.5, race_ms=600_000).laps == 9
    worked = race_fuel(76_000, 2.5, race_ms=600_000)
    # seven done in 8:52, the eighth under way as the time runs out
    assert (worked.laps, worked.fuel, worked.fuel_one_more) == (8, 20.0, 22.5)
    # a ninth is driven by an average under 75 s: eight done before the ten minutes are
    assert worked.one_more_under_ms == Fraction(600_000, 8)
    assert race_fuel(worked.one_more_under_ms - 1, 2.5, race_ms=600_000).laps == 9
    assert race_fuel(worked.one_more_under_ms, 2.5, race_ms=600_000).laps == 8


def test_a_race_is_a_time_or_a_number_of_laps_and_fuel_is_used():
    for wrong in ({}, {"race_ms": 600_000, "race_laps": 8}, {"race_laps": 0}, {"race_ms": 0}):
        with pytest.raises(ValueError):
            race_fuel(75_000, 2.5, **wrong)
    for no_fuel in (None, 0, -1.0):
        with pytest.raises(ValueError, match="fuel a lap"):
            race_fuel(75_000, no_fuel, race_laps=8)
