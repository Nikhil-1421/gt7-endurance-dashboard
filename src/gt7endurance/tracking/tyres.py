"""tyre surface temperatures over a lap.

telemetry carries one surface temperature per tyre in every packet, in the
order front left, front right, rear left, rear right. it carries no core
temperature, wear or compound. per lap this keeps the average, the lowest
and the highest reading of each tyre.
"""

from dataclasses import dataclass

POSITIONS = ("front_left", "front_right", "rear_left", "rear_right")


@dataclass(frozen=True)
class LapTyreTemps:
    average: tuple[float, float, float, float]
    low: tuple[float, float, float, float]
    peak: tuple[float, float, float, float]
    samples: int
    complete: bool

    def as_dict(self) -> dict:
        return {
            "average": [round(v, 2) for v in self.average],
            "low": [round(v, 2) for v in self.low],
            "peak": [round(v, 2) for v in self.peak],
            "samples": self.samples,
            "complete": self.complete,
        }


class TyreAccumulator:
    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self._sums = [0.0, 0.0, 0.0, 0.0]
        self._low = [float("inf")] * 4
        self._peak = [float("-inf")] * 4
        self._samples = 0

    def add(self, temps) -> None:
        for i, value in enumerate(temps):
            self._sums[i] += value
            if value < self._low[i]:
                self._low[i] = value
            if value > self._peak[i]:
                self._peak[i] = value
        self._samples += 1

    def take(self, complete: bool) -> LapTyreTemps | None:
        """the figures gathered since the last reset, then start again.

        `complete` says whether every part of the lap was seen.
        """
        result = None
        if self._samples:
            result = LapTyreTemps(
                average=tuple(total / self._samples for total in self._sums),
                low=tuple(self._low),
                peak=tuple(self._peak),
                samples=self._samples,
                complete=complete,
            )
        self.reset()
        return result
