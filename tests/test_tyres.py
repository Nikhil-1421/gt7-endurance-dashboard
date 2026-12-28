from dataclasses import dataclass
from fractions import Fraction

import pytest

from gt7endurance.tracking import tyres
from gt7endurance.tracking.tyres import (
    COMPOUNDS, POSITIONS, TyreAccumulator, change_laps, check_change, fitted, lap_for_new_tyres,
    pace_laps, spoiled_laps, stop_first_laps, summarise_sets,
)


@dataclass(frozen=True)
class Fitted:
    id: int
    run: int
    from_lap: int
    compound: str


@dataclass(frozen=True)
class Lap:
    run: int
    lap_number: int
    duration_ms: int | None
    kind: str = "normal"
    excluded: bool = False
    barred: bool = False
    tyre_temps: dict | None = None


def temps(value, samples, complete=True):
    return {"average": [value, value + 2, value - 1, value - 1], "samples": samples,
            "complete": complete}


def test_nothing_gathered_gives_nothing():
    assert TyreAccumulator().take(complete=True) is None


def test_average_low_and_peak_per_tyre():
    tyres = TyreAccumulator()
    for temps in ((60.0, 70.0, 55.0, 56.0), (64.0, 90.0, 55.0, 58.0), (62.0, 80.0, 55.0, 54.0)):
        tyres.add(temps)

    lap = tyres.take(complete=True)

    assert lap.average == (62.0, 80.0, 55.0, 56.0)
    assert lap.low == (60.0, 70.0, 55.0, 54.0)
    assert lap.peak == (64.0, 90.0, 55.0, 58.0)
    assert (lap.samples, lap.complete) == (3, True)
    assert len(POSITIONS) == 4


def test_taking_starts_a_fresh_lap():
    tyres = TyreAccumulator()
    tyres.add((90.0, 90.0, 90.0, 90.0))
    assert tyres.take(complete=False).complete is False
    tyres.add((50.0, 51.0, 52.0, 53.0))
    assert tyres.take(complete=True).peak == (50.0, 51.0, 52.0, 53.0)
    assert tyres.take(complete=True) is None


def test_reset_discards_what_was_gathered():
    tyres = TyreAccumulator()
    tyres.add((90.0, 90.0, 90.0, 90.0))
    tyres.reset()
    assert tyres.take(complete=True) is None


def test_stored_form_is_rounded():
    tyres = TyreAccumulator()
    tyres.add((60.123456, 61.0, 62.0, 63.0))
    tyres.add((60.0, 61.0, 62.0, 63.0))
    stored = tyres.take(complete=True).as_dict()
    assert stored["average"] == [pytest.approx(60.06), 61.0, 62.0, 63.0]
    assert stored == {"average": [60.06, 61.0, 62.0, 63.0], "low": [60.0, 61.0, 62.0, 63.0],
                      "peak": [60.12, 61.0, 62.0, 63.0], "samples": 2, "complete": True}


def test_a_lap_is_on_the_latest_set_fitted_at_or_before_it():
    sets = [Fitted(1, 1, 1, "RM"), Fitted(2, 1, 30, "RS")]
    assert [fitted(sets, 1, lap).compound for lap in (1, 29, 30, 31)] == ["RM", "RM", "RS", "RS"]


def test_a_lap_before_any_set_has_no_compound():
    assert fitted([], 1, 5) is None
    assert fitted([Fitted(1, 1, 10, "RM")], 1, 9) is None


def test_a_set_does_not_carry_into_a_restarted_game_session():
    sets = [Fitted(1, 1, 1, "RM")]
    assert fitted(sets, 2, 1) is None
    assert fitted(sets + [Fitted(2, 2, 1, "RH")], 2, 4).compound == "RH"


def test_only_known_compounds_and_laps_that_exist_are_accepted():
    check_change("RM", 1, 1)
    check_change("W", 13, 12)
    for compound, from_lap in (("XX", 1), ("rm", 1), ("RM", 0), ("RM", 14)):
        with pytest.raises(ValueError):
            check_change(compound, from_lap, 12)
    assert COMPOUNDS["RM"] == "Racing Medium" and len(COMPOUNDS) == 13


def test_each_set_is_summarised_from_its_own_laps():
    sets = [Fitted(2, 1, 4, "RS"), Fitted(1, 1, 1, "RM")]
    laps = [
        Lap(1, 1, 90_000, kind="start", tyre_temps=temps(60.0, 100)),
        Lap(1, 2, 84_000, tyre_temps=temps(70.0, 300)),
        Lap(1, 3, 95_001, kind="pit", tyre_temps=temps(64.0, 100, complete=False)),
        Lap(1, 4, 83_000, tyre_temps=temps(80.0, 50)),
        Lap(1, 5, None),
        Lap(1, 6, 82_001, excluded=True),
        Lap(1, 7, 82_500),
    ]
    medium, soft = summarise_sets(sets, laps)

    assert (medium.tyre_set.compound, medium.laps, medium.counted_laps) == ("RM", 3, 1)
    assert (medium.average_ms, medium.fastest_ms) == (Fraction(84_000), 84_000)
    # 100 packets at 60 and 300 at 70; the lap seen in part is left out
    assert medium.average_temps == pytest.approx((67.5, 69.5, 66.5, 66.5))
    assert medium.temp_laps == 2

    # lap 4, the first on the new set, is a tyre-change lap and does not count
    assert (soft.tyre_set.compound, soft.laps, soft.counted_laps) == ("RS", 4, 1)
    assert (soft.average_ms, soft.fastest_ms) == (Fraction(82_500), 82_500)
    assert (soft.pace.laps, soft.pace.drop_ms) == (1, None)
    assert soft.average_temps == pytest.approx((80.0, 82.0, 79.0, 79.0))


def test_a_set_with_no_laps_yet_has_no_figures():
    (summary,) = summarise_sets([Fitted(1, 1, 3, "RH")], [Lap(1, 1, 90_000), Lap(1, 2, 84_000)])
    assert (summary.laps, summary.counted_laps, summary.average_ms, summary.fastest_ms,
            summary.average_temps) == (0, 0, None, None, None)


def test_tyres_picked_late_in_a_lap_count_from_the_next_one():
    # coming into the pits, with the finish line still ahead
    assert lap_for_new_tyres(31, 0.97) == 32
    assert lap_for_new_tyres(31, 0.5) == 32
    # stopped just after the finish line, or already on the way out
    assert lap_for_new_tyres(32, 0.04) == 32
    assert lap_for_new_tyres(32, 0.49) == 32
    # a slow lap can cover more than the measured distance
    assert lap_for_new_tyres(31, 1.02) == 32


def test_tyres_count_from_the_lap_in_progress_when_the_position_is_unknown():
    assert lap_for_new_tyres(31, None) == 31


def test_the_laps_either_side_of_a_tyre_change_do_not_count_for_pace():
    sets = [Fitted(1, 1, 1, "RM"), Fitted(2, 1, 30, "RS"), Fitted(3, 2, 1, "RH"),
            Fitted(4, 2, 12, "RH")]
    assert change_laps(sets) == {(1, 29), (1, 30), (2, 11), (2, 12)}

    laps = [Lap(1, 28, 84_000), Lap(1, 29, 95_000), Lap(1, 30, 88_000), Lap(1, 31, 83_000),
            Lap(1, 1, 90_000, kind="start")]
    assert [(l.lap_number, l.kind) for l in pace_laps(laps, sets)] == [
        (28, "normal"), (29, "pit"), (30, "pit"), (31, "normal"), (1, "start")]
    assert [l.kind for l in pace_laps(laps, [])] == ["normal"] * 4 + ["start"]


def test_pace_over_a_set_is_reported_with_its_summary():
    sets = [Fitted(1, 1, 1, "RM")]
    laps = [Lap(1, 1, 90_000, kind="start")] + [
        Lap(1, number, time) for number, time in
        ((2, 84_400), (3, 84_500), (4, 84_600), (5, 85_100), (6, 85_400))]
    (summary,) = summarise_sets(sets, laps)
    assert summary.pace.best_ms == 84_500
    assert summary.pace.drop_ms == Fraction(1_600, 3)
    assert summary.pace.trend_ms_per_lap == 260


@dataclass(frozen=True)
class Stop:
    source: str
    run: int | None
    lap_number: int | None


def test_stops_seen_in_telemetry_spoil_their_laps_like_tyre_changes():
    sets = [Fitted(1, 1, 1, "RM"), Fitted(2, 1, 30, "RS")]
    stops = [Stop("telemetry", 1, 30), Stop("telemetry", 1, 55), Stop("manual", None, None),
             Stop("telemetry", 2, 1)]
    assert stop_first_laps(sets, stops) == {(1, 30), (1, 55)}
    assert spoiled_laps(sets, stops) == {(1, 29), (1, 30), (1, 54), (1, 55)}
    laps = [Lap(1, 53, 84_000), Lap(1, 54, 99_000), Lap(1, 55, 95_000), Lap(1, 56, 83_000)]
    assert [l.kind for l in pace_laps(laps, sets, stops)] == ["normal", "pit", "pit", "normal"]
    assert [l.kind for l in pace_laps(laps, sets)] == ["normal"] * 4


def test_what_a_tyre_change_with_nothing_said_is_taken_to_be():
    # one compound allowed: that one, whatever came off
    assert tyres.assumed(("RH",), None) == ("RH", tyres.ONLY)
    assert tyres.assumed(("RH",), "RM") == ("RH", tyres.ONLY)
    # two allowed and the car on one of them: the other
    assert tyres.assumed(("RH", "RM"), "RH") == ("RM", tyres.OTHER)
    assert tyres.assumed(("RH", "RM"), "RM") == ("RH", tyres.OTHER)
    # two allowed and the car on neither, three allowed, or none given: what came off, to be asked about
    assert tyres.assumed(("RH", "RM"), "RS") == ("RS", tyres.SAME)
    assert tyres.assumed(("RH", "RM", "RS"), "RM") == ("RM", tyres.SAME)
    assert tyres.assumed((), "RM") == ("RM", tyres.SAME)
    # nothing known of what came off, and more than one it could be: nothing is taken
    assert tyres.assumed((), None) is None
    assert tyres.assumed(("RH", "RM"), None) is None
