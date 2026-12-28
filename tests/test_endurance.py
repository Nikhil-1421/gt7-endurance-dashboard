"""a whole race from start to flag, with the interruptions a long evening brings.

every packet of the race is built, encrypted and put through the same
pipeline, tracker and storage as live reception. along the way packets go
missing, the stream falls silent across the end of a lap, the app is closed
and reopened four times (once with the car in its pit box, once for the whole
of a stop), and the
state message the dashboard is drawn from is worked out once a simulated
minute. at the end the stored record is set against what the simulated car
actually did.

the short race runs with the rest of the tests. the eight-hour one takes a
few minutes and runs on request:

    python -m pytest -m soak
"""

import json
import sys
import time as real_time

import pytest

from builders import FakeTime
from endurance_sim import Car, Feed, TICK_NS
from gt7endurance.storage.store import SessionConfig, Store
from gt7endurance.telemetry import TelemetryPipeline, TelemetryReceiver
from gt7endurance.calc import pace as pace_calc
from gt7endurance.tools.serve import Server
from gt7endurance.tracking import tyres as tyre_rules
from gt7endurance.tracking.session import SessionTracker

TICKS_PER_SECOND = 60000 / 1001
COMPOUNDS = ("RM", "RH")
# a state message is worked out every second in use; it has to stay well inside that
STATE_BUDGET_S = 0.5
MEMORY_BUDGET_MB = 64


def ticks(seconds: float) -> int:
    return round(seconds * TICKS_PER_SECOND)


def peak_memory_mb() -> float | None:
    try:
        import resource
    except ImportError:
        return None
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return peak / 1e6 if sys.platform == "darwin" else peak / 1e3


class Race:
    """one simulated race and the tracker following it."""

    def __init__(self, folder, hours: float):
        self.folder = folder
        self.hours = hours
        self.time = FakeTime()
        self.car = Car()
        race = ticks(hours * 3600)
        # packets that never arrive: four short gaps, and one silence long enough to span a lap
        self.gaps = [(round(race * share), round(race * share) + ticks(3))
                     for share in (0.10, 0.35, 0.60, 0.85)]
        self.silence = (round(race * 0.40), round(race * 0.40) + ticks(100))
        # the app is closed and reopened: at once, and after 45 s away
        self.restarts = {round(race * 0.25): 0, round(race * 0.62): ticks(45)}
        self.away = []
        self.feed = Feed(self.car, start_ns=self.time.mono, drop=[*self.gaps, self.silence])
        self.server = Server()
        self.store = self.server.store
        self.store.close()
        self.store = self.server.store = Store(folder / "data" / "sessions.db",
                                               wall_ms=self.time.wall_ms)
        session = SessionTracker.create(
            self.store, SessionConfig(duration_ms=round(hours * 3_600_000)),
            self.time.mono_ns, self.time.wall_ms)
        self.session_id = session.session_id
        session.set_tyres(COMPOUNDS[0], 1)
        self.notices = []
        self.state_seconds = []
        self.states = 0
        self.away_for_a_stop = False
        self.taps = 0
        self._attach(session)

    def _attach(self, session: SessionTracker) -> None:
        self.session = self.server.session = session
        session.on_change = self.notices.append
        self.pipeline = TelemetryPipeline(on_sample=session.on_sample)
        # never run: it only gives the server a link status and the latest packet
        self.server.receiver = TelemetryReceiver("192.0.2.1", self.pipeline,
                                                 clock_ns=self.time.mono_ns)
        self.server.console_ip = "192.0.2.1"

    def restart(self, away_ticks: int = 0) -> None:
        """close the app and open it again, as a crash or a reboot would."""
        self.store.close()
        if away_ticks:
            self.away.append((self.feed.index + 1, self.feed.index + 1 + away_ticks))
            for _ in range(away_ticks):
                self.feed.index += 1
                self.car.tick()
            self.time.follow(self.feed.now_ns())
        self.store = self.server.store = Store(self.folder / "data" / "sessions.db",
                                               wall_ms=self.time.wall_ms)
        self._attach(SessionTracker.resume(self.store, self.session_id, self.time.mono_ns,
                                           self.time.wall_ms))

    def run(self) -> None:
        early_peak = None
        race = ticks(self.hours * 3600)
        while True:
            for when, datagram in self.feed.step():
                self.time.follow(when)
                self.pipeline.feed(datagram, when)
            index = self.feed.index

            if index in self.restarts:
                self.restart(self.restarts[index])
            in_box = self.car.stopped is not None
            if in_box and not self.car.served and len(self.car.stops) == 2 \
                    and not self.away_for_a_stop:
                # the third stop is made with the app closed from pit entry until after it
                self.away_for_a_stop = True
                self.restart(ticks(75))
            made = len(self.car.stops) + (1 if in_box and self.car.served else 0)
            if made > self.taps:
                # the driver taps the new tyres on the phone while the car is worked on,
                # or once the app is open again
                self.taps += 1
                self.session.set_tyres(COMPOUNDS[self.taps % len(COMPOUNDS)])
                if self.taps == 2:
                    # and the app is reopened with the second stop half done
                    self.restart()
            if index % ticks(60) == 0:
                started = real_time.perf_counter()
                state = self.server.state()
                json.dumps(state)
                self.state_seconds.append(real_time.perf_counter() - started)
                self.states += 1
            if early_peak is None and index >= race // 8:
                early_peak = peak_memory_mb()
            if index > race and self.session.outlook().finished:
                break
        # a few seconds past the flag
        for _ in range(ticks(5)):
            for when, datagram in self.feed.step():
                self.time.follow(when)
                self.pipeline.feed(datagram, when)
        self.memory_growth_mb = None if early_peak is None else peak_memory_mb() - early_peak

    def unseen(self) -> list[tuple[int, int]]:
        """packet ids that never reached the tracker, as half-open ranges."""
        first = self.car.packet_id - self.feed.index
        return [(first + a, first + b) for a, b in sorted([*self.gaps, self.silence, *self.away])]


def check(race: Race) -> None:
    car, store, session_id = race.car, race.store, race.session_id
    laps = store.laps(session_id)
    driven = car.lap_times

    # every lap driven is there once, in order, and none that was not driven
    assert [(lap.run, lap.lap_number) for lap in laps] == [(1, n) for n in sorted(driven)]

    # a lap that ended while nothing was arriving has no time unless the game still reported
    # it afterwards, which it does for the last lap completed before packets came back
    completed_at = car.lap_completed_at
    untimed = set()
    for start, end in race.unseen():
        ended_unseen = [n for n in sorted(driven) if start <= completed_at[n] < end]
        untimed.update(ended_unseen[:-1])
    for lap in laps:
        if lap.lap_number in untimed:
            assert (lap.duration_ms, lap.source) == (None, "missing")
        else:
            assert (lap.duration_ms, lap.source) == (driven[lap.lap_number], "telemetry")
    assert laps[0].kind == "start"

    # the clock ran through everything, on real time
    simulated_ms = (race.feed.now_ns() - race.feed.start_ns - 120 * TICK_NS) // 1_000_000
    assert abs(race.session.clock.elapsed_ms() - simulated_ms) <= 2
    assert race.session.outlook().finished

    # each stop is recorded once, against the lap it was made on, with what went in
    stops = store.pit_stops(session_id)
    assert [stop.lap_number for stop in stops] == [stop["lap"] for stop in car.stops]
    partly = []
    for number, (stored, real) in enumerate(zip(stops, car.stops), start=1):
        assert stored.source == "telemetry"
        if stored.detail.get("partly_seen"):
            # reopened with the stop under way or over: the fuel is a least figure that
            # still accounts for nearly all of it, and the tyres were not seen to change
            partly.append(number)
            assert real["fuel_added"] - 3.0 <= stored.detail["fuel_added"] <= real["fuel_added"] + 0.1
            assert stored.detail["tyres_changed"] is None
        else:
            assert stored.detail["tyres_changed"] is True
            assert stored.detail["fuel_added"] == pytest.approx(real["fuel_added"], abs=0.2)
    assert partly == [2, 3]

    # each set of tyres tapped in the pits counts from the lap after its stop
    sets = store.tyre_sets(session_id)
    assert [(s.from_lap, s.compound) for s in sets] == \
        [(1, COMPOUNDS[0])] + [(stop["lap"], COMPOUNDS[(n + 1) % len(COMPOUNDS)])
                               for n, stop in enumerate(car.stops)]
    assert len(race.session.stints()) == len(car.stops) + 1

    # every lap seen from start to finish has its trace, and no other lap has one
    traced = store.traced_laps(session_id)
    assert set(traced) == {lap.id for lap in laps if lap.ticks is not None}
    assert all(kept + missed == lap.ticks for lap in laps if lap.id in traced
               for kept, missed in [traced[lap.id]])
    # and the lap in progress is being set against the fastest of them that counts and was
    # driven on the compound on the car now
    reference, sets = race.session.delta()["reference"], store.tyre_sets(session_id)
    on_now = tyre_rules.compound_on(sets, laps[-1].run, laps[-1].lap_number + 1)
    assert reference["compound"] == on_now
    assert reference["ms"] == min(lap.duration_ms for lap in laps if lap.id in traced
                                  and (lap.run, lap.lap_number) in counted_laps(race.session)
                                  and tyre_rules.compound_on(sets, lap.run, lap.lap_number) == on_now)

    # the interruptions were noticed and written down
    events = [event.type for event in store.events(session_id)]
    assert events.count("session_recovered") == 4
    assert events.count("telemetry_gap") >= 5
    assert events.count("session_started") == 1

    race.trace_bytes = sum(len(row[0]) for row in store._db.execute(
        "select data from lap_traces"))

    # nothing slowed down or piled up
    assert race.states >= 1
    assert max(race.state_seconds) < STATE_BUDGET_S
    if race.memory_growth_mb is not None:
        assert race.memory_growth_mb < MEMORY_BUDGET_MB


def counted_laps(session):
    """the laps that count towards pace, as the dashboard marks them."""
    store, session_id = session.store, session.session_id
    seen = tyre_rules.pace_laps(store.laps(session_id), store.tyre_sets(session_id),
                                store.pit_stops(session_id))
    return {(lap.run, lap.lap_number) for lap in pace_calc.eligible(seen)}


def test_a_forty_minute_race_with_interruptions_is_recorded_as_driven(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    race = Race(tmp_path, hours=40 / 60)
    monkeypatch.setattr("endurance_sim.STOP_BELOW", 72.0)
    race.run()
    assert len(race.car.stops) >= 2
    check(race)


@pytest.mark.soak
def test_an_eight_hour_race_with_interruptions_is_recorded_as_driven(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    race = Race(tmp_path, hours=8)
    race.run()
    assert len(race.car.lap_times) > 400 and len(race.car.stops) >= 10
    check(race)
    # eight hours of traces, every packet, in a few megabytes
    print(f"traces: {race.trace_bytes / 1e6:.1f} MB, slowest state {max(race.state_seconds):.3f} s")
    assert race.trace_bytes < 40e6
    print(f"\n{len(race.car.lap_times)} laps, {len(race.car.stops)} stops, "
          f"{race.pipeline.stats.as_dict()}, slowest state {max(race.state_seconds) * 1000:.0f} ms, "
          f"memory growth {race.memory_growth_mb} MB")
