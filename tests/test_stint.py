from fractions import Fraction

from gt7endurance.calc.stint import StintLap, stint_delta, suggested_life


def lap(number, *sectors, left_out=None):
    return StintLap(number, tuple(sectors), tuple(left_out or [""] * len(sectors)))


def verdicts(delta):
    return [[cell.verdict for cell in lap.sectors] for lap in delta.laps]


def test_the_second_lap_is_set_against_the_first():
    delta = stint_delta([lap(10, 30_000, 31_000, 32_000), lap(11, 30_400, 31_050, 31_500)])
    assert verdicts(delta) == [["first"] * 3, ["lost", "same", "gained"]]
    second = delta.laps[1]
    assert [cell.delta_ms for cell in second.sectors] == [400, 50, -500]
    # 50 ms net over 93 s is inside the band for a lap
    assert (second.delta_ms, second.compared, second.verdict) == (-50, 3, "same")
    assert (second.lap_number, second.stint_lap) == (11, 2)
    assert delta.laps[0].verdict is None


def test_later_laps_are_set_against_the_average_of_up_to_three_before():
    delta = stint_delta([lap(1, 30_000), lap(2, 30_300), lap(3, 30_600), lap(4, 30_900),
                         lap(5, 31_200)])
    # lap 4 against (30000 + 30300 + 30600) / 3; lap 5 against laps 2 to 4
    assert delta.laps[3].sectors[0].reference_ms == 30_300
    assert delta.laps[4].sectors[0].reference_ms == 30_600
    assert [l.sectors[0].delta_ms for l in delta.laps[1:]] == [300, 450, 600, 600]


def test_the_band_for_the_same_is_half_a_percent_of_the_reference():
    delta = stint_delta([lap(1, 30_000, 30_000, 30_000), lap(2, 30_150, 30_151, 29_849)])
    assert verdicts(delta)[1] == ["same", "lost", "gained"]


def test_a_sector_left_out_is_not_compared_and_is_no_measure_for_later_laps():
    out_lap = lap(4, 46_305, 32_368, 31_015, left_out=["pit", "", ""])
    delta = stint_delta([out_lap, lap(5, 31_003, 31_702, 31_169), lap(6, 30_288, 31_313, 30_722)])
    assert verdicts(delta) == [["pit", "first", "first"], ["first", "gained", "same"],
                               ["gained", "gained", "gained"]]
    # lap 5 is compared in two of its three sectors
    assert (delta.laps[1].compared, delta.laps[1].delta_ms) == (2, -666 + 154)
    # lap 6's first sector is set against lap 5 alone, not the 46 s in the pits
    assert delta.laps[2].sectors[0].reference_ms == 31_003


def test_an_untimed_sector_is_shown_as_such():
    delta = stint_delta([lap(1, 30_000, 30_000), lap(2, None, 30_100)])
    assert verdicts(delta)[1] == ["untimed", "same"]


def test_three_losing_laps_in_a_row_are_a_fade_from_the_first_of_them():
    times = [30_000, 30_000, 30_020, 30_010, 30_200, 30_400, 30_650]
    delta = stint_delta([lap(n, t) for n, t in enumerate(times, start=1)])
    assert [l.verdict for l in delta.laps] == [None, "same", "same", "same", "lost", "lost", "lost"]
    assert (delta.fading_since, delta.fading_by) == (5, "laps")


def test_two_losing_laps_or_a_recovery_are_not_a_fade():
    slow_two = stint_delta([lap(n, t) for n, t in enumerate(
        [30_000, 30_000, 30_000, 30_200, 30_400], start=1)])
    assert slow_two.fading_since is None
    recovered = stint_delta([lap(n, t) for n, t in enumerate(
        [30_000, 30_000, 30_200, 30_400, 30_650, 30_000, 30_010, 30_000], start=1)])
    assert [l.verdict for l in recovered.laps][-3:] == ["gained", "gained", "gained"]
    assert (recovered.fading_since, recovered.drop) == (None, 0)


def test_a_slow_drift_is_caught_by_the_drop_from_the_best_three():
    # 40 ms a lap: no lap loses enough against the three before it, but the average slides
    times = [30_000 + 40 * n for n in range(12)]
    delta = stint_delta([lap(n + 1, t) for n, t in enumerate(times)])
    assert all(l.verdict == "same" for l in delta.laps[1:])
    # the best three average 30,040. 0.8% off that is 240.3 ms, first passed by laps 8 to 10.
    # of those, lap 8 is 240 off and lap 9 is 280: the fade is put at lap 9, not at the end
    # of the three laps it took to show
    assert (delta.fading_since, delta.fading_by) == (9, "drop")
    assert delta.drop == Fraction(30_400 - 30_040, 30_040)


def test_laps_with_a_sector_left_out_stay_out_of_the_drop():
    laps = [lap(1, 30_000), lap(2, 30_000), lap(3, 30_000), lap(4, 34_000, left_out=["off"]),
            lap(5, 30_000), lap(6, 30_010)]
    delta = stint_delta(laps)
    assert delta.fading_since is None
    assert delta.drop == Fraction(10, 3) / 30_000


def test_too_few_clean_laps_give_no_drop():
    delta = stint_delta([lap(1, 30_000), lap(2, 30_000), lap(3, 31_000)])
    assert (delta.drop, delta.fading_since) == (None, None)
    assert stint_delta([]).laps == ()


def test_the_le_mans_stint_on_mediums():
    # laps 4 to 10 of the recorded race, eight sectors. lap 4 left the pits in its first
    # sector; laps 7 and 9 each went off the line in one
    recorded = [
        lap(4, 46305, 32368, 31015, 31538, 31874, 32017, 31967, 33171,
            left_out=["pit", "", "", "", "", "", "", ""]),
        lap(5, 31003, 31702, 31169, 31795, 31374, 31874, 32753, 32000),
        lap(6, 30288, 31313, 30722, 31749, 31503, 31585, 32805, 32587),
        lap(7, 30149, 31344, 31955, 31909, 32256, 32085, 32427, 32447,
            left_out=["", "", "off", "", "", "", "", ""]),
        lap(8, 30260, 31314, 31210, 32105, 31979, 32282, 32063, 32540),
        lap(9, 31092, 32382, 31081, 32063, 31637, 34439, 32612, 31801,
            left_out=["", "", "", "", "", "off", "", ""]),
        lap(10, 30257, 32104, 30500, 31833, 31420, 31573, 32015, 31499),
    ]
    delta = stint_delta(recorded)
    assert [l.verdict for l in delta.laps] == [None, "gained", "gained", "same", "same", "lost",
                                               "gained"]
    assert verdicts(delta)[3][2] == "off" and verdicts(delta)[5][5] == "off"
    # lap 5 has no first sector to compare, since lap 4 spent its own in the pits
    assert (delta.laps[1].compared, round(delta.laps[1].delta_ms)) == (7, -1283)
    # seven laps on a fresh set, and the last three clean ones are the best three: no fade
    assert (delta.fading_since, delta.drop) == (None, 0)


def test_suggested_stint_length():
    # fading from the set's lap 15: the 14 before it were the useful ones
    assert suggested_life(17, 22, 15) == (14, "fading")
    # no fade by the entered length: good for a little longer
    assert suggested_life(22, 22, None) == (24, "no fade yet")
    assert suggested_life(25, 22, None) == (27, "no fade yet")
    # nothing to say mid-stint with no fade, unless an earlier set of the compound faded
    assert suggested_life(10, 22, None) is None
    assert suggested_life(3, 22, None, earlier_fades=(19, 17)) == (16, "earlier set")
    assert suggested_life(3, None, None, earlier_fades=(19,)) == (18, "earlier set")
    # a suggestion that is the entered figure is no suggestion
    assert suggested_life(17, 14, 15) is None
    assert suggested_life(2, None, 1) == (1, "fading")


def test_laps_with_no_sectors_at_all_give_nothing_and_do_not_break():
    # before there is a racing line no lap has sectors
    delta = stint_delta([StintLap(n, (), ()) for n in range(1, 8)])
    assert [l.verdict for l in delta.laps] == [None] * 7
    assert (delta.fading_since, delta.drop) == (None, None)
