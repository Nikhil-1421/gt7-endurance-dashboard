from fractions import Fraction

import pytest

from gt7endurance.tracking import cartest
from gt7endurance.tracking.cartest import Run


def run(car, average, best, clean=5, track="bh", compound="RS", driver="nik", **more):
    return Run(car=car, track=track, compound=compound, driver=driver, clean=clean,
               average_ms=average, best_ms=best, **more)


def test_two_cars_with_a_full_run_at_the_same_place_are_scored():
    # the second car is one percent slower on average and half a percent on its best lap,
    # lasts two thirds as long on a set and uses a quarter more fuel
    quick = run("a", 90_000, 89_000, life=12, fuel_per_lap=2.0, feel={"cornering": 5, "braking": 3})
    slow = run("b", 90_900, 89_445, life=8, fuel_per_lap=2.5)
    ranking = cartest.rank([quick, slow])
    first, second = ranking.scored
    assert (first.car, second.car) == ("a", "b") and not ranking.waiting
    # the quickest, longest-lasting and lightest on fuel is 100 for each; a mean feel of 4 is 75
    assert first.parts == {"pace": 100, "tyres": 100, "feel": 75, "fuel": 100, "best": 100}
    assert first.score == Fraction(40 * 100 + 30 * 100 + 15 * 75 + 10 * 100 + 5 * 100, 100)
    # one percent slower is 25 off; half a percent is 12.5 off; 8 of 12 laps; 2.0 of 2.5 litres
    assert second.parts == {"pace": 75, "tyres": Fraction(200, 3), "fuel": 80, "best": Fraction(175, 2)}
    # with no feel given, the other four parts share the whole score
    assert second.score == (40 * 75 + 30 * Fraction(200, 3) + 10 * 80 + 5 * Fraction(175, 2)) / 85
    assert (first.tests, first.tracks, first.ruled_out) == (1, 1, False)


def test_cars_are_only_set_against_each_other_at_the_same_place():
    here = run("a", 90_000, 89_000)
    for elsewhere in (run("b", 80_000, 79_000, track="spa"), run("b", 80_000, 79_000, compound="RM"),
                      run("b", 80_000, 79_000, driver="sam"), run("b", 80_000, 79_000, conditions=(("surface", "wet"),))):
        ranking = cartest.rank([here, elsewhere])
        assert not ranking.scored
        assert [(one.car, one.why) for one in ranking.waiting] == [("a", cartest.ALONE), ("b", cartest.ALONE)]


def test_a_car_that_cannot_be_scored_says_why():
    ranking = cartest.rank([
        run("a", 90_000, 89_000), run("b", 90_500, 89_500),
        run("short", 89_000, 88_000, clean=3), run("short", 89_500, 88_500, clean=2, track="spa"),
        run("untimed", None, None, clean=0), run("gone", None, None, clean=0, ruled_out=True),
        run("lonely", 95_000, 94_000, track="spa")])
    assert [one.car for one in ranking.scored] == ["a", "b"]
    assert [(one.car, one.why, one.clean) for one in ranking.waiting] == [
        ("lonely", cartest.ALONE, 0), ("short", cartest.TOO_SHORT, 3), ("untimed", cartest.NO_LAPS, 0),
        ("gone", cartest.RULED_OUT, 0)]


def test_a_short_run_is_not_scored_and_gives_way_to_a_full_one():
    # three laps that count do not make a run, however quick
    ranking = cartest.rank([run("a", 90_000, 89_000), run("b", 85_000, 84_000, clean=3)])
    assert not ranking.scored
    # a full run stands in place of a quicker short one at the same place
    kept = cartest.best_runs([run("b", 85_000, 84_000, clean=3), run("b", 91_000, 90_000), run("b", 90_500, 90_100)])
    assert [(one.average_ms, one.clean) for one in kept] == [(90_500, 5)]


def test_a_car_driven_at_several_places_takes_the_mean_of_its_marks():
    ranking = cartest.rank([
        run("a", 90_000, 89_000), run("b", 90_900, 89_000),
        run("a", 120_600, 119_000, track="spa"), run("b", 120_000, 119_000, track="spa")])
    by_car = {one.car: one for one in ranking.scored}
    # a is quickest at one track and half a percent off at the other; b the other way about, by one percent
    assert by_car["a"].parts["pace"] == Fraction(100 + 87.5) / 2 and by_car["b"].parts["pace"] == Fraction(75 + 100, 2)
    assert by_car["a"].tests == 2 and by_car["a"].tracks == 2
    assert [one.car for one in ranking.scored] == ["a", "b"]


def test_a_part_is_marked_only_where_two_cars_have_it():
    ranking = cartest.rank([run("a", 90_000, 89_000, life=10, fuel_per_lap=2.0), run("b", 90_000, 89_000)])
    assert all(set(one.parts) == {"pace", "best"} for one in ranking.scored)


def test_a_mark_never_leaves_0_to_100():
    ranking = cartest.rank([run("a", 90_000, 89_000), run("b", 99_000, 98_000)])
    assert ranking.scored[1].parts == {"pace": 0, "best": 0}


def test_wet_weather_tyres_are_on_the_board_and_not_in_the_score():
    wet = [run("a", 100_000, 99_000, compound="W"), run("b", 101_000, 100_000, compound="W")]
    assert cartest.rank(wet) == cartest.Ranking((), (), cartest.WEIGHTS)
    assert [row.run.car for row in cartest.board(wet, "bh")] == ["a", "b"]


def test_a_ruled_out_car_keeps_its_score_and_goes_below_the_rest():
    ranking = cartest.rank([run("a", 90_000, 89_000, ruled_out=True), run("b", 90_900, 89_900)])
    assert [(one.car, one.ruled_out) for one in ranking.scored] == [("b", False), ("a", True)]


def test_the_weights_are_the_drivers_to_change():
    runs = [run("a", 90_000, 89_890), run("b", 90_900, 89_000)]
    assert [one.car for one in cartest.rank(runs).scored] == ["a", "b"]
    # with only the fastest lap counting, the order turns over
    only_best = cartest.rank(runs, {"pace": 0, "tyres": 0, "feel": 0, "fuel": 0, "best": 100})
    assert [one.car for one in only_best.scored] == ["b", "a"] and only_best.scored[0].score == 100
    assert cartest.weights_given({"fuel": 25}) == {"pace": 40, "tyres": 30, "feel": 15, "fuel": 25, "best": 5}
    for bad in ({"speed": 10}, {"pace": -1}, {"pace": 101}, {"pace": True}, dict.fromkeys(cartest.PARTS, 0)):
        with pytest.raises(ValueError):
            cartest.weights_given(bad)
    # a car whose every part has been given no weight has nothing to be ranked by
    assert [one.score for one in cartest.rank(runs, {"pace": 0, "best": 0}).scored] == [0, 0]


def test_feel_is_whole_marks_from_1_to_5():
    assert cartest.feel_given({"kerbs": 2, "cornering": 5}) == {"cornering": 5, "kerbs": 2}
    for bad in ({"noise": 3}, {"braking": 0}, {"braking": 6}, {"braking": 2.5}, {"braking": True}):
        with pytest.raises(ValueError):
            cartest.feel_given(bad)
    # feel is a car's own and needs no second car to be marked, only a score to go into
    ranking = cartest.rank([run("a", 90_000, 89_000, feel={"braking": 1}), run("b", 90_000, 89_000, feel={"braking": 5})])
    assert [one.parts["feel"] for one in ranking.scored] == [100, 0] and [one.car for one in ranking.scored] == ["b", "a"]


def test_a_tracks_board_is_quickest_first_with_the_gap_to_the_first():
    runs = [run("a", 90_400, 89_000), run("b", 90_000, 89_500), run("c", 91_000, 88_000, compound="RM"),
            run("d", 80_000, 79_000, track="spa"), run("a", 90_000, 89_900, driver="sam")]
    rows = cartest.board(runs, "bh", compound="RS", driver="nik")
    assert [(row.run.car, row.gap_ms) for row in rows] == [("b", None), ("a", 400)]
    rows = cartest.board(runs, "bh", by="best")
    assert [(row.run.car, row.run.driver, row.gap_ms) for row in rows] == [
        ("c", "nik", None), ("a", "nik", 1000), ("b", "nik", 1500), ("a", "sam", 1900)]
    with pytest.raises(ValueError):
        cartest.board(runs, "bh", by="luck")


def test_the_best_average_at_each_track_is_on_whichever_compound_it_was():
    runs = [run("a", 90_400, 89_000), run("a", 91_000, 90_000, compound="RM"), run("a", 120_000, 119_000, track="spa"),
            run("b", 90_000, 89_500), run("b", 70_000, 69_000, track="elsewhere")]
    found = cartest.by_track(runs, ["bh", "spa"])
    assert {car: {track: one.average_ms for track, one in at.items()} for car, at in found.items()} == {
        "a": {"bh": 90_400, "spa": 120_000}, "b": {"bh": 90_000}}


def test_what_to_test_next():
    runs = [run("a", 90_000, 89_000), run("b", 90_900, 89_900), run("c", 89_000, 88_000, clean=2),
            run("d", 95_000, 94_000, track="spa")]
    ranking = cartest.rank(runs)
    assert cartest.worth_testing(runs, ranking) == [
        cartest.Next("finish", "c", "bh", "RS"),      # a run too short to count
        cartest.Next("second", "a", "bh", "RS"),      # the leading car on one compound only
        cartest.Next("rival", "d", "spa", "RS")]      # a car with nothing beside it
    assert cartest.worth_testing(runs, ranking, at_most=1) == [cartest.Next("finish", "c", "bh", "RS")]
    assert cartest.worth_testing([], cartest.rank([])) == []


def test_the_same_runs_in_any_order_give_the_same_ranking():
    runs = [run("a", 90_000, 89_000, life=12), run("b", 90_000, 89_000, life=12), run("c", 90_300, 89_100, life=9),
            run("a", 120_000, 119_000, track="spa"), run("c", 119_000, 118_000, track="spa")]
    assert cartest.rank(runs) == cartest.rank(runs[::-1]) == cartest.rank(runs[2:] + runs[:2])
    # two cars level on everything are in order of name, so that the order does not move about
    level = [run("b", 90_000, 89_000), run("a", 90_000, 89_000), run("c", 90_000, 89_000)]
    assert [one.car for one in cartest.rank(level).scored] == ["a", "b", "c"]


# tyre wear, read off a photograph of the game's tyre bars

def test_wear_is_the_most_worn_tyre_over_the_laps_the_set_did():
    found = cartest.wear({"fl": 64, "fr": 70, "rl": 82, "rr": 85}, 6)
    # 36 percent of the front left in 6 laps is 6 a lap; from 100 down to 10 is 15 laps
    assert found == cartest.Wear("fl", Fraction(6), 15)
    assert cartest.wear({"fl": 91.5, "fr": 88.25, "rl": 95, "rr": 95}, 5) == cartest.Wear("fr", Fraction(47, 20), 38)
    # nothing worn is no rate to go by; two corners level take the first
    assert cartest.wear(dict.fromkeys(cartest.CORNERS, 100), 3) == cartest.Wear("fl", Fraction(0), None)
    for left, laps in (({"fl": 50, "fr": 50, "rl": 50}, 5), ({"fl": 50, "fr": 50, "rl": 50, "rr": 101}, 5),
                       ({"fl": 50, "fr": 50, "rl": 50, "rr": -1}, 5), ({"fl": 50, "fr": 50, "rl": 50, "rr": "50"}, 5),
                       (dict.fromkeys(cartest.CORNERS, 50), 0), (dict.fromkeys(cartest.CORNERS, 50), 2.5),
                       (dict.fromkeys(cartest.CORNERS, 50), 1000), ({**dict.fromkeys(cartest.CORNERS, 50), "spare": 50}, 5)):
        with pytest.raises(ValueError):
            cartest.wear_given(left, laps)


def test_tyres_are_marked_on_wear_where_two_cars_were_photographed():
    # b wears its worst tyre half as fast again as a
    a = run("a", 90_000, 89_000, wear_rate=Fraction(4), life=6)
    b = run("b", 90_000, 89_000, wear_rate=Fraction(6), life=9)
    by_car = {one.car: one for one in cartest.rank([a, b]).scored}
    assert (by_car["a"].parts["tyres"], by_car["b"].parts["tyres"]) == (100, Fraction(200, 3))
    # a car not photographed is not marked against two that were, even with a life from its laps
    c = run("c", 90_000, 89_000, life=12)
    by_car = {one.car: one for one in cartest.rank([a, b, c]).scored}
    assert "tyres" not in by_car["c"].parts and by_car["a"].parts["tyres"] == 100
    # with only one photographed, all are marked on the laps a set lasted
    by_car = {one.car: one for one in cartest.rank([a, c]).scored}
    assert (by_car["a"].parts["tyres"], by_car["c"].parts["tyres"]) == (50, 100)
