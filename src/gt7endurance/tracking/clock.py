"""session timekeeping.

elapsed time is measured on a monotonic clock while the process is alive.
a monotonic clock does not survive a restart, so the wall-clock time of the
start is persisted and used once, on recovery, to re-anchor the monotonic
clock. drift_ms() exposes any disagreement between the two clocks (a
sleeping laptop, an adjusted system clock) instead of hiding it.

a monotonic clock stops while the computer sleeps. the wall clock alone is
not trusted to say so, since it can be set by hand; catch_up() is for when
something else agrees with it (tracking/session.py).
"""

import time
from dataclasses import dataclass, replace
from fractions import Fraction
from typing import Callable

NOT_STARTED = "not_started"
RUNNING = "running"
ENDED = "ended"


def wall_clock_ms() -> int:
    return time.time_ns() // 1_000_000


@dataclass(frozen=True)
class ClockState:
    # None when the race has no time limit: a race of a set number of laps
    duration_ms: int | None
    started_wall_ms: int | None = None
    adjust_ms: int = 0
    ended_elapsed_ms: int | None = None


class SessionClock:
    def __init__(
        self,
        state: ClockState,
        mono_ns: Callable[[], int] = time.monotonic_ns,
        wall_ms: Callable[[], int] = wall_clock_ms,
    ):
        if state.duration_ms is not None and state.duration_ms <= 0:
            raise ValueError("duration must be positive")
        self._state = state
        self._mono_ns = mono_ns
        self._wall_ms = wall_ms
        self._anchor_ns: int | None = None
        self.recovered = False
        # game-clock milliseconds per real millisecond (see tracking/clockrate.py)
        self.rate = Fraction(1)

        if self.status == RUNNING:
            since_start_ms = max(0, wall_ms() - state.started_wall_ms)
            self._anchor_ns = mono_ns() - since_start_ms * 1_000_000
            self.recovered = True

    def set_duration(self, duration_ms: int | None) -> None:
        """the race turns out to be this long: said once it was already running."""
        if duration_ms is not None and duration_ms <= 0:
            raise ValueError("duration must be positive")
        self._state = replace(self._state, duration_ms=duration_ms)

    @property
    def state(self) -> ClockState:
        return self._state

    @property
    def status(self) -> str:
        if self._state.started_wall_ms is None:
            return NOT_STARTED
        if self._state.ended_elapsed_ms is not None:
            return ENDED
        return RUNNING

    def start(self, at_ns: int | None = None) -> None:
        """start now, or at a monotonic timestamp in the recent past (a packet's arrival)."""
        if self.status != NOT_STARTED:
            raise RuntimeError(f"cannot start a clock that is {self.status}")
        now_ns = self._mono_ns()
        self._anchor_ns = now_ns if at_ns is None else at_ns
        since_ms = (now_ns - self._anchor_ns) // 1_000_000
        self._state = replace(self._state, started_wall_ms=self._wall_ms() - since_ms)

    def adjust(self, delta_ms: int) -> None:
        """shift elapsed time, to line the clock up with the in-game clock."""
        if self.status != RUNNING:
            raise RuntimeError(f"cannot adjust a clock that is {self.status}")
        self._state = replace(self._state, adjust_ms=self._state.adjust_ms + delta_ms)

    def catch_up(self, missed_ms: int) -> None:
        """move elapsed time on by time the monotonic clock did not count, as when the computer slept."""
        if self.status != RUNNING:
            raise RuntimeError(f"cannot move on a clock that is {self.status}")
        if missed_ms < 0:
            raise ValueError("a clock is only ever moved on")
        self._anchor_ns -= missed_ms * 1_000_000

    def began_earlier(self, by_ms: int) -> None:
        """the start turns out to have been this long before the moment the clock was
        started at: everything since is that much further on."""
        if self.status != RUNNING:
            raise RuntimeError(f"cannot move the start of a clock that is {self.status}")
        if by_ms < 0:
            raise ValueError("a start is only ever found to have been earlier")
        self._anchor_ns -= by_ms * 1_000_000
        self._state = replace(self._state, started_wall_ms=self._state.started_wall_ms - by_ms)

    def end(self, at_wall_ms: int | None = None) -> None:
        """end now, or as of a moment gone by: when the car was last on the road."""
        if self.status != RUNNING:
            raise RuntimeError(f"cannot end a clock that is {self.status}")
        elapsed = self.real_elapsed_ms()
        if at_wall_ms is not None:
            elapsed = min(elapsed, max(0, at_wall_ms - self._state.started_wall_ms))
        self._state = replace(self._state, ended_elapsed_ms=elapsed)

    def real_elapsed_ms(self, at_ns: int | None = None) -> int | None:
        """real time since the start, now or at a given monotonic timestamp."""
        if self.status == NOT_STARTED:
            return None
        if self.status == ENDED:
            return self._state.ended_elapsed_ms
        now_ns = self._mono_ns() if at_ns is None else at_ns
        return max(0, (now_ns - self._anchor_ns) // 1_000_000)

    def scale(self, real_ms: int) -> int:
        """a real duration since the start, as the game's clock counts it."""
        return max(0, int(real_ms * self.rate) + self._state.adjust_ms)

    def elapsed_ms(self, at_ns: int | None = None) -> int | None:
        """session time on the game's clock, now or at a given monotonic timestamp."""
        real = self.real_elapsed_ms(at_ns)
        return None if real is None else self.scale(real)

    def remaining_ms(self, at_ns: int | None = None) -> int | None:
        elapsed = self.elapsed_ms(at_ns)
        if elapsed is None or self._state.duration_ms is None:
            return None
        return max(0, self._state.duration_ms - elapsed)

    def expired(self, at_ns: int | None = None) -> bool:
        elapsed = self.elapsed_ms(at_ns)
        return elapsed is not None and self._state.duration_ms is not None \
            and elapsed >= self._state.duration_ms

    def drift_ms(self) -> int | None:
        """wall-clock elapsed minus monotonic elapsed, while running."""
        if self.status != RUNNING:
            return None
        wall = self._wall_ms() - self._state.started_wall_ms
        mono = (self._mono_ns() - self._anchor_ns) // 1_000_000
        return wall - mono
