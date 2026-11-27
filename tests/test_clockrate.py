"""which clock the game times laps on, using lap times recorded on the ps5."""

from fractions import Fraction

import pytest

from gt7endurance.tracking.clockrate import GAME, REAL, classify, rate

# (packets in the lap, lap time the game reported)
SINGLE_PLAYER_RACE = [(5120, 85_340), (4736, 78_929), (4459, 74_324)]
ONLINE_LOBBY = [(5455, 91_000)]


@pytest.mark.parametrize("ticks, duration_ms", SINGLE_PLAYER_RACE)
def test_single_player_race_laps_follow_the_game_clock(ticks, duration_ms):
    assert classify(duration_ms, ticks) == GAME
    assert abs(duration_ms - ticks * 1000 / 60) < 8
    assert abs(duration_ms - ticks * 1001 / 60) > 60


@pytest.mark.parametrize("ticks, duration_ms", ONLINE_LOBBY)
def test_online_lobby_laps_follow_real_time(ticks, duration_ms):
    assert classify(duration_ms, ticks) == REAL


def test_first_lap_of_the_race_is_not_decisive():
    # its timing began a few packets before the lap counter moved
    assert classify(75_934, 4553) is None


def test_short_or_inconsistent_laps_are_not_decisive():
    assert classify(10_000, 600) is None           # the two clocks differ by 10 ms here
    assert classify(90_000, 5000) is None          # matches neither
    assert classify(0, 5000) is None
    assert classify(90_000, 0) is None


def test_boundary_of_what_can_be_told_apart():
    assert classify(round(2000 * 1000 / 60), 2000) == GAME
    assert classify(round(1000 * 1000 / 60), 1000) is None


def test_rates():
    assert rate(GAME) == Fraction(1000, 1001)
    assert rate(REAL) == rate(None) == rate("conflict") == 1
    # eight nominal hours on the game clock take 28.8 s longer in real time
    assert 8 * 3600 / rate(GAME) - 8 * 3600 == Fraction(144, 5)
