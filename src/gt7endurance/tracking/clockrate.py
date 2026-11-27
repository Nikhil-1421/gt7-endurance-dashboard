"""which clock the game's own timing follows.

packets arrive every 1001/60000 s of real time. measured on the ps5:
  - in an online lobby, a lap's reported time equals the real time it took
  - in a single-player race, it equals packets / 60, which is 0.1% less

a race's length is counted on the same clock as its lap times, so a
single-player race lasts 0.1% longer in real time than its nominal length.
one clean lap is enough to tell the two apart: over 75 s they differ by 75 ms,
while a reported lap time is within a packet of one of them.
"""

from fractions import Fraction

REAL = "real"
GAME = "game"
CONFLICT = "conflict"

REAL_RATE = Fraction(1)
GAME_RATE = Fraction(1000, 1001)
TOLERANCE_MS = Fraction(1001, 60)


def classify(duration_ms: int, ticks: int) -> str | None:
    """the clock a lap's reported time agrees with, or None when it cannot be told."""
    if ticks <= 0 or duration_ms <= 0:
        return None
    off_game = abs(duration_ms - Fraction(ticks * 1000, 60))
    off_real = abs(duration_ms - Fraction(ticks * 1001, 60))
    if off_game <= TOLERANCE_MS < off_real:
        return GAME
    if off_real <= TOLERANCE_MS < off_game:
        return REAL
    return None


def rate(mode: str | None) -> Fraction:
    """game-clock milliseconds per real millisecond."""
    return GAME_RATE if mode == GAME else REAL_RATE
