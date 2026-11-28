import pytest

from gt7endurance.tracking.progress import TICK_S, LapProgress


def drive(progress, speed_mps, seconds):
    for _ in range(round(seconds / TICK_S)):
        progress.add(speed_mps)


def test_nothing_is_known_until_a_lap_is_seen_from_its_start():
    progress = LapProgress()
    drive(progress, 50.0, 10)
    assert progress.fraction() is None and progress.fraction(4000) is None


def test_distance_is_speed_added_up_over_packets():
    progress = LapProgress()
    progress.lap_started()
    drive(progress, 50.0, 20)
    assert progress.fraction(4000) == pytest.approx(0.25, abs=0.001)
    assert progress.fraction() is None


def test_a_lap_seen_whole_becomes_the_measure_for_the_next():
    progress = LapProgress()
    progress.lap_started()
    drive(progress, 50.0, 80)
    progress.lap_completed(whole=True)
    assert progress.reference_m == pytest.approx(4000, abs=2)
    assert progress.fraction() == 0
    drive(progress, 40.0, 75)
    # the measured lap is used in preference to the listed track length
    assert progress.fraction(9999) == pytest.approx(0.75, abs=0.001)


def test_a_lap_seen_in_part_does_not_become_the_measure():
    progress = LapProgress()
    progress.lap_started()
    drive(progress, 50.0, 80)
    progress.lap_completed(whole=True)
    drive(progress, 50.0, 30)
    progress.lap_completed(whole=False)
    assert progress.reference_m == pytest.approx(4000, abs=2)


def test_standing_still_and_missed_packets():
    progress = LapProgress()
    progress.lap_started()
    drive(progress, 0.0, 30)
    assert progress.fraction(4000) == 0
    progress.add(60.0, packets=60)
    assert progress.fraction(4000) == pytest.approx(60 * 60 * TICK_S / 4000)
    progress.add(-3.0)
    assert progress.fraction(4000) == pytest.approx(60 * 60 * TICK_S / 4000)


def test_losing_track_of_the_lap_forgets_the_distance_but_not_the_measure():
    progress = LapProgress()
    progress.lap_started()
    drive(progress, 50.0, 80)
    progress.lap_completed(whole=True)
    progress.lost()
    drive(progress, 50.0, 10)
    assert progress.fraction() is None
    progress.lap_completed(whole=False)
    drive(progress, 50.0, 8)
    assert progress.fraction() == pytest.approx(0.1, abs=0.001)
