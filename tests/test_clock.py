import pytest

from builders import FakeTime
from gt7endurance.tracking.clock import ENDED, NOT_STARTED, RUNNING, ClockState, SessionClock

HOUR_MS = 3_600_000


def make_clock(time, duration_ms=8 * HOUR_MS, state=None):
    return SessionClock(state or ClockState(duration_ms), time.mono_ns, time.wall_ms)


def test_new_clock_has_not_started_and_reports_no_time():
    clock = make_clock(FakeTime())
    assert clock.status == NOT_STARTED
    assert clock.elapsed_ms() is None
    assert clock.remaining_ms() is None
    assert clock.expired() is False
    assert clock.drift_ms() is None
    assert clock.recovered is False


def test_elapsed_and_remaining_follow_the_monotonic_clock():
    time = FakeTime()
    clock = make_clock(time, duration_ms=HOUR_MS)
    clock.start()
    assert (clock.status, clock.elapsed_ms(), clock.remaining_ms()) == (RUNNING, 0, HOUR_MS)

    time.advance_ms(1_234_567)
    assert clock.elapsed_ms() == 1_234_567
    assert clock.remaining_ms() == HOUR_MS - 1_234_567
    assert clock.state.started_wall_ms == 1_800_000_000_000


def test_elapsed_is_whole_milliseconds_rounded_down():
    time = FakeTime()
    clock = make_clock(time)
    clock.start()
    time.mono += 1_999_999
    assert clock.elapsed_ms() == 1
    time.mono += 1
    assert clock.elapsed_ms() == 2


def test_elapsed_at_a_given_timestamp():
    time = FakeTime(mono_ns=10_000_000_000)
    clock = make_clock(time)
    clock.start()
    time.advance_ms(60_000)
    assert clock.elapsed_ms(at_ns=10_000_000_000 + 90_491_000_000) == 90_491
    assert clock.elapsed_ms() == 60_000


def test_wall_clock_jumps_do_not_move_a_running_clock():
    time = FakeTime()
    clock = make_clock(time)
    clock.start()
    time.advance_ms(10_000)
    time.wall += 3_600_000
    assert clock.elapsed_ms() == 10_000
    assert clock.drift_ms() == 3_600_000


def test_drift_shows_a_monotonic_clock_that_stopped_during_sleep():
    time = FakeTime()
    clock = make_clock(time)
    clock.start()
    time.advance_ms(60_000)
    time.wall += 300_000
    assert clock.elapsed_ms() == 60_000
    assert clock.drift_ms() == 300_000


def test_expiry_at_the_configured_duration():
    time = FakeTime()
    clock = make_clock(time, duration_ms=1_000)
    clock.start()
    time.advance_ms(999)
    assert (clock.remaining_ms(), clock.expired()) == (1, False)
    time.advance_ms(1)
    assert (clock.remaining_ms(), clock.expired()) == (0, True)
    time.advance_ms(5_000)
    assert (clock.remaining_ms(), clock.expired(), clock.elapsed_ms()) == (0, True, 6_000)


def test_adjust_shifts_elapsed_and_is_kept_in_state():
    time = FakeTime()
    clock = make_clock(time)
    clock.start()
    time.advance_ms(30_000)
    clock.adjust(2_500)
    assert clock.elapsed_ms() == 32_500
    clock.adjust(-4_000)
    assert clock.elapsed_ms() == 28_500
    assert clock.state.adjust_ms == -1_500


def test_adjust_cannot_take_elapsed_below_zero():
    time = FakeTime()
    clock = make_clock(time)
    clock.start()
    clock.adjust(-10_000)
    assert clock.elapsed_ms() == 0


def test_end_freezes_elapsed_time():
    time = FakeTime()
    clock = make_clock(time)
    clock.start()
    time.advance_ms(45_000)
    clock.end()
    time.advance_ms(99_000)
    assert (clock.status, clock.elapsed_ms()) == (ENDED, 45_000)
    assert clock.state.ended_elapsed_ms == 45_000
    assert clock.drift_ms() is None


def test_game_clock_rate_scales_shown_time_but_not_real_time():
    from fractions import Fraction

    time = FakeTime()
    clock = make_clock(time, duration_ms=HOUR_MS)
    clock.start()
    clock.rate = Fraction(1000, 1001)
    time.advance_ms(1_001_000)

    assert clock.real_elapsed_ms() == 1_001_000
    assert clock.elapsed_ms() == 1_000_000
    assert clock.remaining_ms() == HOUR_MS - 1_000_000
    assert clock.scale(2_002_000) == 2_000_000

    clock.adjust(500)
    assert clock.elapsed_ms() == 1_000_500
    clock.end()
    assert (clock.state.ended_elapsed_ms, clock.elapsed_ms()) == (1_001_000, 1_000_500)


def test_invalid_transitions_are_refused():
    time = FakeTime()
    clock = make_clock(time)
    with pytest.raises(RuntimeError):
        clock.end()
    with pytest.raises(RuntimeError):
        clock.adjust(1)
    clock.start()
    with pytest.raises(RuntimeError):
        clock.start()
    clock.end()
    for action in (clock.start, clock.end, lambda: clock.adjust(1)):
        with pytest.raises(RuntimeError):
            action()


def test_duration_must_be_positive():
    with pytest.raises(ValueError):
        make_clock(FakeTime(), duration_ms=0)


def test_running_clock_recovers_after_a_restart_using_the_wall_clock():
    time = FakeTime()
    clock = make_clock(time)
    clock.start()
    time.advance_ms(20 * 60_000)
    clock.adjust(1_500)
    saved = clock.state

    # a new process: the monotonic clock starts somewhere unrelated; 90 s have passed
    later = FakeTime(mono_ns=777_000_000, wall_ms=time.wall + 90_000)
    recovered = make_clock(later, state=saved)

    assert recovered.recovered is True
    assert recovered.status == RUNNING
    assert recovered.elapsed_ms() == 20 * 60_000 + 90_000 + 1_500
    assert recovered.drift_ms() == 0
    later.advance_ms(10_000)
    assert recovered.elapsed_ms() == 20 * 60_000 + 100_000 + 1_500


def test_ended_and_unstarted_clocks_reload_unchanged():
    time = FakeTime()
    clock = make_clock(time)
    assert make_clock(FakeTime(), state=clock.state).status == NOT_STARTED

    clock.start()
    time.advance_ms(5_000)
    clock.end()
    reloaded = make_clock(FakeTime(wall_ms=time.wall + 10**9), state=clock.state)
    assert (reloaded.status, reloaded.elapsed_ms(), reloaded.recovered) == (ENDED, 5_000, False)
