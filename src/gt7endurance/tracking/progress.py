"""how far round the lap the car is, worked out from speed.

telemetry has no lap distance. the distance covered on the lap in progress is
speed added up over its packets. set against the distance of the last lap
seen whole, it says whether the car is near the start of a lap or near its
end, which is what decides the lap a pit stop's new tyres belong to.
"""

TICK_S = 1001 / 60000


class LapProgress:
    def __init__(self):
        self.reference_m: float | None = None
        # none until a lap has been seen from its start
        self._metres: float | None = None

    def lap_started(self) -> None:
        self._metres = 0.0

    def lost(self) -> None:
        self._metres = None

    def lap_completed(self, whole: bool) -> None:
        """the lap counter went up on a packet that was seen."""
        if whole and self._metres:
            self.reference_m = self._metres
        self._metres = 0.0

    def add(self, speed_mps: float, packets: int = 1) -> None:
        if self._metres is not None:
            self._metres += max(speed_mps, 0.0) * TICK_S * packets

    def fraction(self, fallback_m: float | None = None) -> float | None:
        """distance covered on this lap as a share of a lap; None when it cannot be known."""
        reference = self.reference_m or fallback_m
        if self._metres is None or not reference:
            return None
        return self._metres / reference
