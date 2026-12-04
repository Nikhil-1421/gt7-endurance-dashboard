"""a whole race as the console would send it, packet by packet, for long-run tests.

the car goes round a circle at a steady speed that falls a little with each
lap on a set of tyres, burns fuel, and stops for fuel and tyres the way the
one stop recorded on a ps5 looked: taken over by the game in a single packet,
stationary while the tyres reset to one temperature and the fuel climbs, then
away again. the data is made up; what it tests is that the tracker keeps
count over many hours and through interruptions, not anything about the game.
"""

import math
import random

from builders import build_datagram

TICK_NS = 1_001_000_000 // 60
TICK_S = 1001 / 60000
RADIUS = 500.0
PACE = 50.0
FADE_PER_LAP = 0.0015
TANK = 100.0
FUEL_PER_LAP = 2.5
REFUEL_LPS = 3.0
STOP_BELOW = 12.0
# where the pit box is, as a share of the lap: just past the finish line
BOX_AT = 0.02
WAIT_BEFORE_SERVICE = 600
WAIT_AFTER_SERVICE = 300
RACING_TEMPS = (78.0, 79.5, 71.0, 72.5)
NEW_TYRE_TEMP = 60.0
CAR_CODE = 3531


class Car:
    """produces the fields of each packet in turn and remembers what really happened."""

    def __init__(self, first_packet_id=10_000):
        self.packet_id = first_packet_id
        self.lap = 0
        self.angle = 0.0
        self.fuel = TANK
        self.temps = RACING_TEMPS
        self.speed = 0.0
        self.last_lap = -1
        self.stint_lap = 0
        self.lap_started = None
        self.stopped = None
        self.served = False
        # what was driven: lap number -> lap time in ms, and each stop's fuel added
        self.lap_times = {}
        # the packet each lap ended on
        self.lap_completed_at = {}
        self.stops = []
        self.on_grid = 120

    def fields(self) -> dict:
        x, z = RADIUS * math.cos(self.angle), RADIUS * math.sin(self.angle)
        return {"packet_id": self.packet_id, "lap_count": self.lap, "speed_mps": self.speed,
                "fuel_level": self.fuel, "fuel_capacity": TANK, "tyre_temps": self.temps,
                "last_lap_raw": self.last_lap, "position": (x, 0.0, z), "car_code": CAR_CODE}

    def tick(self) -> dict:
        """advance one packet and return its fields."""
        self.packet_id += 1
        if self.on_grid:
            self.on_grid -= 1
            if not self.on_grid:
                self.lap, self.lap_started = 1, self.packet_id
                self.speed = PACE
        elif self.stopped is not None:
            self._in_the_box()
        else:
            self._race()
        return self.fields()

    def _race(self) -> None:
        self.speed = PACE * (1 - FADE_PER_LAP * self.stint_lap)
        before = self.angle
        self.angle += self.speed * TICK_S / RADIUS
        self.fuel -= FUEL_PER_LAP * self.speed * TICK_S / (2 * math.pi * RADIUS)
        self.temps = tuple(t + 0.3 * math.sin(self.packet_id / 400) for t in RACING_TEMPS)
        if self.angle >= 2 * math.pi:
            self.angle -= 2 * math.pi
            ticks = self.packet_id - self.lap_started
            self.last_lap = round(ticks * 1001 / 60)
            self.lap_times[self.lap] = self.last_lap
            self.lap_completed_at[self.lap] = self.packet_id
            self.lap += 1
            self.stint_lap += 1
            self.lap_started = self.packet_id
        box = 2 * math.pi * BOX_AT
        if self.fuel < STOP_BELOW and before < box <= self.angle:
            # the game takes the car over: from racing speed to nothing in one packet
            self.speed = 0.0
            self.stopped = 0
            self.served = False

    def _in_the_box(self) -> None:
        self.stopped += 1
        if self.stopped <= WAIT_BEFORE_SERVICE:
            return
        if not self.served:
            self.temps = (NEW_TYRE_TEMP,) * 4
            self.served = True
            self._low = self.fuel
        if self.fuel < TANK:
            self.fuel = min(TANK, self.fuel + REFUEL_LPS * TICK_S)
            self._left = WAIT_AFTER_SERVICE
            return
        self._left -= 1
        if self._left <= 0:
            self.stops.append({"lap": self.lap, "fuel_added": TANK - self._low})
            self.stopped = None
            self.stint_lap = 0
            self.speed = PACE


class Feed:
    """delivers a car's packets to a pipeline the way a network might.

    drop is a set of half-open packet-index ranges that never arrive. every
    so often a packet arrives twice, two arrive in the wrong order, and
    something that is not telemetry arrives.
    """

    def __init__(self, car: Car, start_ns=5_000_000_000, drop=(), seed=7):
        self.car = car
        self.index = 0
        self.start_ns = start_ns
        self.drop = tuple(drop)
        self.random = random.Random(seed)
        self.sent = 0
        self._held = None

    def now_ns(self) -> int:
        return self.start_ns + self.index * TICK_NS

    def step(self):
        """the datagrams that arrive on this tick, each with its receive time."""
        self.index += 1
        fields = self.car.tick()
        when = self.now_ns()
        if any(a <= self.index < b for a, b in self.drop):
            return []
        datagram = build_datagram(iv_seed=self.random.getrandbits(32), **fields)
        out = [(when, datagram)]
        if self.index % 997 == 0:
            out.append((when, datagram))
        if self.index % 7001 == 0:
            out.append((when, self.random.randbytes(296)))
            out.append((when, b"not telemetry"))
        if self.index % 4999 == 0:
            # held back one tick, so it arrives after the packet that follows it
            self._held, out = out, []
        elif self._held is not None:
            out, self._held = out + self._held, None
        self.sent += len(out)
        return out
