"""pit stops, recognised from what the car does and where it is.

telemetry has no pit flag. two things in a race recorded on a ps5 give a stop
away.

the work done in the pit box: with the car stationary, all four tyre surface
temperatures jump to one identical value when the tyres are changed, and the
fuel level climbs while the car is refuelled. PitDetector reports those.

being in the pit lane at all. in a single-player race the game takes the car
over at the pit entry: its speed goes from the pit limit to exactly zero in
one packet, it stands at one spot while the game shows the pit lane, and is
then moved to its box in a single packet. no car can do either on a track.
PitLane reports that, and with a racing line to measure against it also says
where the car left the line and where it rejoined. a pit lane driven at the
limiter with no such hand-over, which an online lobby may show, is recognised
by position alone; that path has not been checked against a recording.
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


HALT_FROM_MPS = 8.0
HALT_TO_MPS = 0.05
JUMP_M = 30.0
OFF_LINE_M = 6.0
PIT_ROAD_M = 12.0
PIT_ROAD_MAX_MPS = 95 / 3.6
PIT_ROAD_LENGTH_M = 150.0
REJOINED_MPS = 25.0
TICK_S = 1001 / 60000


@dataclass(frozen=True)
class PitVisit:
    # where the car left the racing line, or was taken over if that is not known
    entered_packet_id: int
    # where it rejoined
    packet_id: int
    # racing line indexes at those two moments; None without a racing line
    entered_index: int | None
    index: int | None
    # "taken over" when the game's hand-over was seen, "position" when only where the car was
    seen_by: str
    # the lap counter went up on the way through: a pit lane passes the finish line
    crossed_line: bool = False


class PitLane:
    """whether the car is in the pit lane, packet by packet."""

    def __init__(self):
        self._reset()

    def _reset(self) -> None:
        self.in_pit = False
        self._previous = None
        self._off_since = None
        self._road_since = None
        self._road_m = 0.0
        self._entered = None
        self._seen_by = None
        self._entered_lap = None
        self._moved_off = False

    def process(self, sample: TelemetrySample, offset: float | None = None,
                index: int | None = None) -> PitVisit | None:
        """feed every packet of a running race, with the distance from the racing line if known.

        returns a visit on the packet the car is back on the track.
        """
        p = sample.packet
        if sample.stream_restarted or p.lap_count < 1:
            self._reset()
            return None
        if p.paused:
            return None
        x, _, z = p.position
        before, self._previous = self._previous, (p.packet_id, p.speed_mps, x, z)

        # the start of the current stretch away from the racing line
        if offset is None or offset <= OFF_LINE_M:
            self._off_since = None
        elif self._off_since is None:
            self._off_since = (p.packet_id, index)

        if not self.in_pit:
            taken_over = False
            if before is not None and p.packet_id - before[0] <= 3:
                halted = before[1] >= HALT_FROM_MPS and p.speed_mps < HALT_TO_MPS
                jumped = ((x - before[2]) ** 2 + (z - before[3]) ** 2) ** 0.5 > JUMP_M
                taken_over = halted or jumped
            if taken_over:
                self._enter(self._off_since or (p.packet_id, index), "taken over", p.lap_count)
            elif offset is not None and offset > PIT_ROAD_M and p.speed_mps <= PIT_ROAD_MAX_MPS:
                # a road beside the track, followed slowly for some distance
                if self._road_since is None:
                    self._road_since, self._road_m = self._off_since, 0.0
                self._road_m += p.speed_mps * TICK_S * (1 + sample.missed_before)
                if self._road_m >= PIT_ROAD_LENGTH_M:
                    self._enter(self._road_since or (p.packet_id, index), "position", p.lap_count)
            else:
                self._road_since = None
            return None

        if p.speed_mps > 1.0:
            self._moved_off = True
        rejoined = (offset <= OFF_LINE_M and p.speed_mps > 5.0) if offset is not None \
            else (self._moved_off and p.speed_mps > REJOINED_MPS)
        if not rejoined:
            return None
        visit = PitVisit(self._entered[0], p.packet_id, self._entered[1], index, self._seen_by,
                         p.lap_count > self._entered_lap)
        previous = self._previous
        self._reset()
        self._previous = previous
        return visit

    def _enter(self, entered: tuple, seen_by: str, lap_count: int) -> None:
        self.in_pit = True
        self._entered = entered
        self._seen_by = seen_by
        self._entered_lap = lap_count
        self._moved_off = False
        self._road_since = None
