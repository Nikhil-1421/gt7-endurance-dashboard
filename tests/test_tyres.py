import pytest

from gt7endurance.tracking.tyres import POSITIONS, TyreAccumulator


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
