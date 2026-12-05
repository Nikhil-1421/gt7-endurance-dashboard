"""lap detection from the telemetry stream.

what a ps5 capture established (docs/telemetry-protocol.md):
  - a lap is complete when lap_count increases, and last_lap holds its time
    in that same packet
  - lap_count 0 -> 1 starts the first lap; it does not complete one
  - the first lap is not a full lap

the tracker never invents a lap time. a lap whose time was not available is
reported with duration None.
"""

from dataclasses import dataclass

from gt7endurance.telemetry.pipeline import TelemetrySample

SOURCE_TELEMETRY = "telemetry"
SOURCE_MISSING = "missing"
KIND_START = "start"
KIND_NORMAL = "normal"

TICK_MS_NUMERATOR = 1001
TICK_MS_DENOMINATOR = 60


@dataclass(frozen=True, slots=True)
class LapEvent:
    run: int
    lap_number: int
    duration_ms: int | None
    source: str
    kind: str
    boundary_observed: bool
    boundary_gap_packets: int
    packet_id: int
    received_ns: int
    fuel_level: float
    ticks: int | None = None


@dataclass(frozen=True, slots=True)
class TrackerState:
    run: int = 1
    lap_count: int | None = None
    reset_from: int | None = None


class LapTracker:
    def __init__(self, state: TrackerState = TrackerState()):
        self.run = state.run
        self._lap_count = state.lap_count
        self._reset_from = state.reset_from
        # a restored tracker did not see what happened while it was away
        self._watching = state.lap_count is None
        self._lap_started_packet_id: int | None = None
        self._lap_start_exact = False

    @classmethod
    def started_at(cls, sample: TelemetrySample) -> "LapTracker":
        """a tracker for a lap that begins with this packet."""
        tracker = cls(TrackerState(lap_count=sample.packet.lap_count))
        tracker._watching = True
        tracker._lap_started_packet_id = sample.packet.packet_id
        tracker._lap_start_exact = sample.missed_before == 0
        return tracker

    @classmethod
    def under_way(cls, lap_count: int) -> "LapTracker":
        """a tracker that joins a session on this lap, whose start it did not see."""
        tracker = cls(TrackerState(lap_count=lap_count))
        tracker._watching = True
        return tracker

    def unseen(self) -> None:
        """what follows was not watched from what came before: the next change of lap is not timed."""
        self._watching = False
        self._lap_started_packet_id = None
        self._lap_start_exact = False

    @property
    def state(self) -> TrackerState:
        return TrackerState(self.run, self._lap_count, self._reset_from)

    @property
    def lap_count(self) -> int | None:
        return self._lap_count

    def current_lap_elapsed_ms(self, packet_id: int) -> int | None:
        """estimate from packets counted since the lap began; None if its start was not seen."""
        if self._lap_started_packet_id is None or packet_id < self._lap_started_packet_id:
            return None
        ticks = packet_id - self._lap_started_packet_id
        return ticks * TICK_MS_NUMERATOR // TICK_MS_DENOMINATOR

    @property
    def lap_started_packet_id(self) -> int | None:
        """the packet the lap in progress began on; None if its start was not seen."""
        return self._lap_started_packet_id

    def current_lap_ticks(self, packet_id: int) -> int | None:
        """packets since the lap in progress began; None if its start was not seen."""
        if self._lap_started_packet_id is None or packet_id < self._lap_started_packet_id:
            return None
        return packet_id - self._lap_started_packet_id

    def process(self, sample: TelemetrySample) -> list[LapEvent]:
        lap_count = sample.packet.lap_count
        if lap_count < 0:
            return []

        observed = self._watching and not sample.stream_restarted
        self._watching = True

        if self._lap_count is None:
            self._lap_count = lap_count
            return []
        if lap_count == self._lap_count:
            return []

        if lap_count < self._lap_count:
            # the counter dropped. wait to see whether it climbs again from the
            # lower value (a new game session) or returns (same session).
            if self._reset_from is None:
                self._reset_from = self._lap_count
            self._lap_count = lap_count
            self._lap_started_packet_id = None
            self._lap_start_exact = False
            return []

        previous = self._lap_count
        if self._reset_from is not None:
            if previous == 0 and lap_count == 1 and self._reset_from == 1:
                # lap 1 given up for the pits or a grid before it was done, and begun again:
                # the same run, and this packet is where its lap 1 begins
                pass
            elif lap_count >= self._reset_from:
                previous = self._reset_from
                observed = False
            else:
                self.run += 1
            self._reset_from = None

        self._lap_count = lap_count
        exact = observed and lap_count - previous == 1 and sample.missed_before == 0
        ticks = None
        if exact and self._lap_start_exact and self._lap_started_packet_id is not None:
            ticks = sample.packet.packet_id - self._lap_started_packet_id
        self._lap_started_packet_id = sample.packet.packet_id if observed else None
        self._lap_start_exact = exact
        return self._completed(previous, lap_count, sample, observed, ticks)

    def _completed(self, previous, lap_count, sample, observed, ticks) -> list[LapEvent]:
        numbers = list(range(max(previous, 1), lap_count))
        single_step = lap_count - previous == 1
        events = []
        for number in numbers:
            is_latest = number == numbers[-1]
            duration = sample.packet.last_lap_ms if is_latest else None
            if duration is not None and duration <= 0:
                duration = None
            events.append(
                LapEvent(
                    run=self.run,
                    lap_number=number,
                    duration_ms=duration,
                    source=SOURCE_TELEMETRY if duration is not None else SOURCE_MISSING,
                    kind=KIND_START if number == 1 else KIND_NORMAL,
                    boundary_observed=observed and single_step,
                    boundary_gap_packets=sample.missed_before,
                    packet_id=sample.packet.packet_id,
                    received_ns=sample.received_ns,
                    fuel_level=sample.packet.fuel_level,
                    ticks=ticks if is_latest else None,
                )
            )
        return events
