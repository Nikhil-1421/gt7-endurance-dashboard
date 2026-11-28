"""pit stops, recognised from what happens to the car while it stands still.

telemetry has no pit flag. what it does show, in a race recorded on a ps5, is
the work done in the pit box: with the car stationary, all four tyre surface
temperatures jump to one identical value when the tyres are changed, and the
fuel level climbs while the car is refuelled. a standstill with neither is
not reported, so a stop with no service is not seen.
"""

from dataclasses import dataclass

from gt7endurance.telemetry.pipeline import TelemetrySample

STILL_MPS = 1.0
MIN_FUEL_ADDED = 0.5
TEMP_JUMP = 1.0
TEMPS_EQUAL = 0.01


@dataclass(frozen=True)
class PitService:
    # the game's lap counter while the car was worked on
    lap_count: int
    started_packet_id: int
    # the packet on which the car moved off
    packet_id: int
    stationary_packets: int
    fuel_added: float
    tyres_changed: bool
    # packets on which the fuel level went up: how long the refuelling took
    fuel_packets: int = 0


class PitDetector:
    def __init__(self):
        self._previous_temps = None
        self._reset()

    def _reset(self) -> None:
        self._started = None
        self._packets = 0
        self._low = self._added = 0.0
        self._level = None
        self._fuel_packets = 0
        self._tyres = False
        self._lap = None

    def process(self, sample: TelemetrySample) -> PitService | None:
        """feed every packet of a running race; returns a stop when the car moves off after one."""
        p = sample.packet
        if sample.stream_restarted:
            self._reset()
            self._previous_temps = None
        if p.lap_count < 1 or p.paused:
            return None

        service = None
        if p.speed_mps < STILL_MPS:
            if self._started is None:
                self._started = p.packet_id
                self._low = p.fuel_level
            self._packets += 1 + sample.missed_before
            if self._level is not None and p.fuel_level > self._level:
                self._fuel_packets += 1 + sample.missed_before
            self._level = p.fuel_level
            self._low = min(self._low, p.fuel_level)
            if p.fuel_level - self._low > self._added:
                self._added = p.fuel_level - self._low
                if self._lap is None and self._added >= MIN_FUEL_ADDED:
                    self._lap = p.lap_count
            if self._new_tyres(p.tyre_temps):
                self._tyres = True
                self._lap = self._lap or p.lap_count
        elif self._started is not None:
            if self._tyres or self._added >= MIN_FUEL_ADDED:
                refuelled = self._added >= MIN_FUEL_ADDED
                service = PitService(self._lap, self._started, p.packet_id, self._packets,
                                     self._added if refuelled else 0.0, self._tyres,
                                     self._fuel_packets if refuelled else 0)
            self._reset()
        self._previous_temps = p.tyre_temps
        return service

    def _new_tyres(self, temps) -> bool:
        before = self._previous_temps
        if before is None or max(temps) - min(temps) > TEMPS_EQUAL:
            return False
        return max(abs(now - then) for now, then in zip(temps, before)) > TEMP_JUMP
