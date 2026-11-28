"""ties the clock, lap tracker, car and track identification and storage together.

a new session is armed, not running. its clock starts by itself on the packet
in which the game's lap counter goes from 0 to 1, which is the start of lap 1.
laps are recorded only while the clock is running, and everything needed to
carry on after a restart is written to storage as it happens.

two time bases are in play. times written to storage are real milliseconds
since the start. times shown and used for projections are on the game's
clock, which in a single-player race runs 0.1% slower; which one applies is
worked out from the first clean lap (tracking/clockrate.py).
"""

import time
from dataclasses import dataclass
from fractions import Fraction
from typing import Callable

from gt7endurance import catalog
from gt7endurance.calc import pace as pace_calc
from gt7endurance.calc.pace import PaceChoice, PaceLap, PaceSummary
from gt7endurance.calc.prediction import Prediction, RaceState, predict
from gt7endurance.calc.scenarios import pace_range
from gt7endurance.calc.stops import (
    FuelLap, FuelRange, FuelUse, NextStop, TyreRange, fuel_range, fuel_use, next_stop, stop_loss,
    tyre_range,
)
from gt7endurance.storage.store import SessionConfig, Store
from gt7endurance.telemetry.pipeline import TelemetrySample
from gt7endurance.tracking import clockrate
from gt7endurance.tracking.clock import NOT_STARTED, RUNNING, SessionClock, wall_clock_ms
from gt7endurance.tracking.laps import KIND_START, LapEvent, LapTracker, TrackerState
from gt7endurance.tracking.pits import PitDetector, PitService
from gt7endurance.tracking.progress import LapProgress
from gt7endurance.tracking.settings import RaceSettings, parse as parse_settings
from gt7endurance.tracking.track import TrackDetector
from gt7endurance.tracking import tyres as tyre_rules
from gt7endurance.tracking.tyres import TyreAccumulator

GAP_EVENT_PACKETS = 60
SILENCE_EVENT_NS = 1_000_000_000
TOUCH_INTERVAL_NS = 5_000_000_000

START_ON_LAP_COUNTER = "lap_counter_0_to_1"
START_MANUAL = "manual"


@dataclass(frozen=True)
class Outlook:
    """everything the live display needs, with projections kept apart from measurements."""

    status: str
    elapsed_ms: int | None
    remaining_ms: int | None
    completed_laps: int
    current_lap_elapsed_ms: int | None
    pace: PaceSummary
    choice: PaceChoice
    prediction: Prediction | None
    fewest: Prediction | None
    most: Prediction | None
    finished: bool
    clock_mode: str | None
    # the compound entered as fitted now, and whether the pace above is from laps on it
    compound: str | None = None
    pace_on_compound: bool = False
    # time taken off the projection for pit stops still to come
    pits: tuple[int, ...] = ()
    # how many of those are stops the tracker worked out are needed
    stops_included: int = 0
    # what one of them is taken to cost before refuelling, and the refuelling on top in all
    stop_loss_ms: Fraction | None = None
    refuel_ms: int = 0


@dataclass(frozen=True)
class StintOutlook:
    """fuel, tyre life and the next stop. all of it estimated."""

    lap_in_progress: int
    # the lap the race is projected to end on, in this run's numbering
    final_lap: int | None
    fuel_use: FuelUse
    fuel: FuelRange | None
    tyre_life_laps: int | None
    tyres: TyreRange | None
    # laps done on earlier sets of the compound now fitted
    previous_sets: tuple[int, ...]
    next_stop: NextStop | None
    # stops needed before the flag at least, for fuel, tyres or the race's rules
    stops_needed: int | None
    # required compounds not used yet; None while no compound has been entered at all
    required_left: tuple[str, ...] | None = None
    stops_made: int = 0
    # stops still owed to the race's minimum
    min_stops_left: int = 0


def lap_in_progress(store: Store, session_id: int) -> tuple[int, int]:
    """the run and the number of the lap being driven, by the last lap counter seen."""
    session = store.session(session_id)
    if session.clock.started_wall_ms is None:
        return session.tracker.run, 1
    return session.tracker.run, max(session.tracker.lap_count or 1, 1)


def set_tyres(store: Store, session_id: int, compound: str, from_lap: int | None = None,
              elapsed_ms: int | None = None) -> int:
    """record the compound the driver says is fitted, from the lap in progress unless told."""
    run, current = lap_in_progress(store, session_id)
    from_lap = current if from_lap is None else from_lap
    tyre_rules.check_change(compound, from_lap, current)
    return store.set_tyres(session_id, run, from_lap, compound, elapsed_ms)


MAX_STOPS_ASSUMED = 40


class SessionTracker:
    def __init__(self, store: Store, session_id: int, clock: SessionClock, laps: LapTracker):
        self.store = store
        self.session_id = session_id
        self.clock = clock
        self.laps = laps
        self.on_lap: Callable[[LapEvent], None] | None = None
        self.on_change: Callable[[str], None] | None = None

        session = store.session(session_id)
        self.config = session.config
        self.car_code = session.car_code
        self.track_id = session.track_id
        self.clock_mode = session.clock_mode
        self.clock.rate = clockrate.rate(session.clock_mode)
        self._track_detector = TrackDetector() if session.track_id is None else None
        self._tyres = TyreAccumulator()
        self._progress = LapProgress()
        self._pits = PitDetector()
        # while armed, the last lap count seen is persisted so that a restart
        # between "on the grid" and "lap 1" still starts the clock
        self._armed_lap_count = session.tracker.lap_count if clock.status == NOT_STARTED else None
        self._armed_watching = False
        self._last_received_ns: int | None = None
        self._last_touch_ns: int | None = None

    @classmethod
    def create(cls, store: Store, config: SessionConfig, mono_ns=time.monotonic_ns,
               wall_ms=wall_clock_ms) -> "SessionTracker":
        session = store.session(store.create_session(config))
        return cls(store, session.id, SessionClock(session.clock, mono_ns, wall_ms), LapTracker())

    @classmethod
    def resume(cls, store: Store, session_id: int, mono_ns=time.monotonic_ns,
               wall_ms=wall_clock_ms) -> "SessionTracker":
        session = store.session(session_id)
        clock = SessionClock(session.clock, mono_ns, wall_ms)
        tracker = cls(store, session.id, clock, LapTracker(session.tracker))
        if clock.recovered:
            down_ms = None
            if session.last_alive_wall_ms is not None:
                down_ms = wall_ms() - session.last_alive_wall_ms
            store.log_event(session.id, "session_recovered", {
                "not_seen_alive_for_ms": down_ms, "lap_count": session.tracker.lap_count,
                "run": session.tracker.run,
            }, clock.real_elapsed_ms())
        return tracker

    @property
    def car(self) -> str | None:
        return self.config.car or None

    @property
    def track(self) -> str | None:
        return self.config.track or None

    # clock

    def start(self) -> None:
        """start the clock by hand. normally the lap counter starts it."""
        self.clock.start()
        self.laps = LapTracker()
        self._progress.lost()
        self._started(START_MANUAL, None, True)

    def adjust_clock(self, delta_ms: int) -> None:
        self.clock.adjust(delta_ms)
        self.store.save_clock(self.session_id, self.clock.state, "clock_adjusted",
                              self.clock.real_elapsed_ms(), {"delta_ms": delta_ms})

    # tyres

    def lap_fraction(self) -> float | None:
        """how far round the lap in progress the car is; None when that cannot be known."""
        if self.clock.status != RUNNING:
            return None
        track = catalog.tracks().get(self.track_id)
        return self._progress.fraction(None if track is None else track.length_m)

    def lap_for_new_tyres(self) -> int:
        """the lap that tyres picked at this moment would count from.

        a pick already waiting for the next lap is the one a new pick replaces,
        so that tapping again corrects it and does not add a second set.
        """
        seen = self.unassigned_tyre_change()
        if seen is not None:
            # the tyres were seen to change, so the lap is known and not estimated
            return seen
        run, current = lap_in_progress(self.store, self.session_id)
        lap = tyre_rules.lap_for_new_tyres(current, self.lap_fraction())
        waiting = [s.from_lap for s in self.store.tyre_sets(self.session_id)
                   if s.run == run and s.from_lap > lap]
        return max(waiting, default=lap)

    def set_tyres(self, compound: str, from_lap: int | None = None) -> int:
        """enter the tyres on the car, from the lap a pit stop now would put them on."""
        if from_lap is None:
            from_lap = self.lap_for_new_tyres()
        return set_tyres(self.store, self.session_id, compound, from_lap,
                         self.clock.real_elapsed_ms())

    def move_tyres(self, tyre_set_id: int, from_lap: int) -> None:
        mine = {s.id: s for s in self.store.tyre_sets(self.session_id)}
        if tyre_set_id not in mine:
            raise ValueError(f"tyre set {tyre_set_id} is not in this session")
        run, current = lap_in_progress(self.store, self.session_id)
        if mine[tyre_set_id].run != run:
            raise ValueError("that set is from before the game session restarted")
        tyre_rules.check_change(mine[tyre_set_id].compound, from_lap, current)
        self.store.move_tyre_set(tyre_set_id, from_lap, self.clock.real_elapsed_ms())

    def set_tyre_life(self, compound: str, laps: int | None) -> None:
        """the laps a set of this compound is meant to last, as the driver judges it."""
        if compound not in tyre_rules.COMPOUNDS:
            raise ValueError(f"compound must be one of {', '.join(tyre_rules.COMPOUNDS)}")
        self.store.set_tyre_life(self.session_id, compound, laps, self.clock.real_elapsed_ms())

    def remove_tyres(self, tyre_set_id: int) -> None:
        if tyre_set_id not in {s.id for s in self.store.tyre_sets(self.session_id)}:
            raise ValueError(f"tyre set {tyre_set_id} is not in this session")
        self.store.remove_tyre_set(tyre_set_id, self.clock.real_elapsed_ms())

    def end(self) -> None:
        self.clock.end()
        self.store.save_clock(self.session_id, self.clock.state, "session_ended",
                              self.clock.real_elapsed_ms())

    def _started(self, trigger: str, packet_id: int | None, observed: bool) -> None:
        self.store.save_tracker(self.session_id, self.laps.state)
        self.store.save_clock(self.session_id, self.clock.state, "session_started", 0, {
            "trigger": trigger, "packet_id": packet_id, "transition_observed": observed})
        self._notify("session clock started")

    # telemetry

    def on_sample(self, sample: TelemetrySample) -> None:
        if self.clock.status == NOT_STARTED:
            self._identify(sample, None)
            self._watch_for_start(sample)
            return
        if self.clock.status != RUNNING:
            return

        elapsed_ms = self.clock.real_elapsed_ms(sample.received_ns)
        self._log_interruptions(sample, elapsed_ms)
        self._identify(sample, elapsed_ms)

        before = self.laps.state
        laps = self.laps.process(sample)
        after = self.laps.state
        if after.run != before.run:
            self.store.log_event(self.session_id, "game_session_restarted", {
                "run": after.run, "packet_id": sample.packet.packet_id}, elapsed_ms)
        if laps:
            # tyre figures belong to a lap only when that one lap was the whole of what was seen
            tyres = self._tyres.take(complete=laps[-1].ticks is not None)
            tyre_temps = {laps[0].lap_number: tyres.as_dict()} if len(laps) == 1 and tyres else {}
            rejected = self.store.record_laps(self.session_id, laps, elapsed_ms, after, tyre_temps)
            if laps[-1].boundary_observed:
                self._progress.lap_completed(whole=len(laps) == 1 and laps[0].ticks is not None)
            else:
                self._progress.lost()
            self._calibrate_clock(laps, elapsed_ms)
            if self.on_lap is not None:
                for lap in laps:
                    if lap not in rejected:
                        self.on_lap(lap)
        elif after != before:
            self.store.save_tracker(self.session_id, after)
            self._tyres.reset()
            self._progress.lost()
        if sample.packet.lap_count >= 1 and not sample.packet.paused and not sample.packet.loading:
            self._tyres.add(sample.packet.tyre_temps)
            self._progress.add(sample.packet.speed_mps, 1 + sample.missed_before)
        service = self._pits.process(sample)
        if service is not None:
            self._record_stop(service, elapsed_ms)

        if self._last_touch_ns is None or sample.received_ns - self._last_touch_ns >= TOUCH_INTERVAL_NS:
            self.store.touch(self.session_id)
            self._last_touch_ns = sample.received_ns

    def _record_stop(self, service: PitService, elapsed_ms: int) -> None:
        """store a pit stop seen in telemetry, against the first lap after it."""
        run, current = lap_in_progress(self.store, self.session_id)
        first_lap = tyre_rules.lap_for_new_tyres(current, self.lap_fraction())
        stopped_ms = round(service.stationary_packets * 1001 / 60)
        if any(s.source == tyre_rules.TELEMETRY and (s.run, s.lap_number) == (run, first_lap)
               for s in self.store.pit_stops(self.session_id)):
            return
        self.store.add_pit_stop(
            self.session_id, stopped_ms, tyre_rules.TELEMETRY,
            started_elapsed_ms=max(0, elapsed_ms - stopped_ms), lap_number=first_lap, run=run,
            detail={"fuel_added": round(service.fuel_added, 2),
                    "fuel_seconds": round(service.fuel_packets * 1001 / 60000, 2),
                    "tyres_changed": service.tyres_changed,
                    "lap_count": service.lap_count,
                    "started_packet_id": service.started_packet_id,
                    "packet_id": service.packet_id})
        if service.tyres_changed:
            self._align_tyres(run, first_lap, elapsed_ms)
        done = [f"{service.fuel_added:.1f} l of fuel"] if service.fuel_added else []
        if service.tyres_changed:
            done.append("new tyres")
        self._notify(f"pit stop: {' and '.join(done)}, {stopped_ms / 1000:.1f} s in the box")

    def _align_tyres(self, run: int, first_lap: int, elapsed_ms: int) -> None:
        """move a tyre pick that is one lap off to the lap the tyres were seen to change on."""
        sets = [s for s in self.store.tyre_sets(self.session_id) if s.run == run]
        if not sets or any(s.from_lap == first_lap for s in sets):
            return
        latest = max(sets, key=lambda s: s.from_lap)
        seen = {s.lap_number for s in self.store.pit_stops(self.session_id)
                if s.source == tyre_rules.TELEMETRY and s.run == run and s.detail
                and s.detail.get("tyres_changed")}
        if abs(latest.from_lap - first_lap) == 1 and latest.from_lap > 1 \
                and latest.from_lap not in seen:
            self.store.move_tyre_set(latest.id, first_lap, elapsed_ms,
                                     "matched to the tyre change seen in telemetry")

    def unassigned_tyre_change(self) -> int | None:
        """the first lap on tyres that were seen to go on but have not been entered; else None."""
        run, current = lap_in_progress(self.store, self.session_id)
        entered = {s.from_lap for s in self.store.tyre_sets(self.session_id) if s.run == run}
        changes = [s.lap_number for s in self.store.pit_stops(self.session_id)
                   if s.source == tyre_rules.TELEMETRY and s.run == run and s.detail
                   and s.detail.get("tyres_changed") and s.lap_number >= current - 1
                   and s.lap_number not in entered
                   and not any(lap > s.lap_number for lap in entered)]
        return max(changes, default=None)

    @property
    def armed_lap_count(self) -> int | None:
        return self._armed_lap_count

    def _watch_for_start(self, sample: TelemetrySample) -> None:
        lap_count = sample.packet.lap_count
        if lap_count < 0:
            return
        previous, self._armed_lap_count = self._armed_lap_count, lap_count
        observed, self._armed_watching = self._armed_watching, True
        if previous == 0 and lap_count == 1:
            self.clock.start(at_ns=sample.received_ns)
            self.laps = LapTracker.started_at(sample)
            self._tyres.reset()
            self._tyres.add(sample.packet.tyre_temps)
            self._progress.lap_started()
            self._last_received_ns = sample.received_ns
            self._started(START_ON_LAP_COUNTER, sample.packet.packet_id, observed)
        elif lap_count != previous:
            self.store.save_tracker(self.session_id, TrackerState(lap_count=lap_count))

    def _identify(self, sample: TelemetrySample, elapsed_ms: int | None) -> None:
        code = sample.packet.car_code
        if code > 0 and code != self.car_code:
            if self.car_code is not None:
                self.store.log_event(self.session_id, "car_changed", {
                    "from": self.car_code, "to": code}, elapsed_ms)
            self.car_code = code
            name = catalog.car_name(code)
            self.store.set_car(self.session_id, code, name, elapsed_ms)
            self.config = self.store.session(self.session_id).config
            self._notify(f"car: {name or f'unknown (code {code})'}")

        if self._track_detector is None:
            return
        match = self._track_detector.process(sample)
        if match is None:
            return
        track = catalog.tracks().get(match.track_id)
        self.track_id = match.track_id
        self._track_detector = None
        self.store.set_track(self.session_id, match.track_id, track.name if track else None, {
            "overlap": round(match.overlap, 4),
            "runner_up_overlap": None if match.runner_up_overlap is None
            else round(match.runner_up_overlap, 4),
        }, elapsed_ms)
        self.config = self.store.session(self.session_id).config
        self._notify(f"track: {track.name if track else f'unknown (id {match.track_id})'}")

    def _calibrate_clock(self, laps: list[LapEvent], elapsed_ms: int) -> None:
        if self.clock_mode == clockrate.CONFLICT:
            return
        for lap in laps:
            if lap.kind == KIND_START or lap.ticks is None or lap.duration_ms is None:
                continue
            mode = clockrate.classify(lap.duration_ms, lap.ticks)
            if mode is None or mode == self.clock_mode:
                continue
            evidence = {"run": lap.run, "lap_number": lap.lap_number,
                        "duration_ms": lap.duration_ms, "ticks": lap.ticks}
            if self.clock_mode is not None:
                # two clean laps disagree: stop trusting the calibration, fall back to real time
                evidence["was"] = self.clock_mode
                mode = clockrate.CONFLICT
            self.clock_mode = mode
            self.clock.rate = clockrate.rate(mode)
            self.store.set_clock_mode(self.session_id, mode, evidence, elapsed_ms)
            self._notify({
                clockrate.GAME: "clock: this race runs on the game's clock, 0.1% slower than real "
                                "time; the session clock now follows it",
                clockrate.REAL: "clock: this session's timing follows real time",
                clockrate.CONFLICT: "clock: lap times disagree about the game's clock; "
                                    "using real time",
            }[mode])

    def _notify(self, message: str) -> None:
        if self.on_change is not None:
            self.on_change(message)

    def _log_interruptions(self, sample: TelemetrySample, elapsed_ms: int) -> None:
        previous_ns, self._last_received_ns = self._last_received_ns, sample.received_ns
        if sample.stream_restarted:
            self.store.log_event(self.session_id, "telemetry_stream_restarted", {
                "packet_id": sample.packet.packet_id}, elapsed_ms)
        if sample.missed_before >= GAP_EVENT_PACKETS:
            self.store.log_event(self.session_id, "telemetry_gap", {
                "missed_packets": sample.missed_before, "packet_id": sample.packet.packet_id,
            }, elapsed_ms)
        elif previous_ns is not None and sample.received_ns - previous_ns >= SILENCE_EVENT_NS:
            self.store.log_event(self.session_id, "telemetry_silence", {
                "silent_ms": (sample.received_ns - previous_ns) // 1_000_000,
                "packet_id": sample.packet.packet_id,
            }, elapsed_ms)

    # outlook

    def outlook(self, packet_id: int | None = None, mode: str = pace_calc.ROLLING,
                manual_pace_ms: int | None = None, fuel_level: float | None = None,
                fuel_capacity: float | None = None) -> Outlook:
        """the session as it stands, and the projection at the chosen pace.

        packet_id is the latest packet's id, used to estimate time spent on the
        lap in progress. when that is unknown the projection is given as a range.

        once a pit stop has been measured in this session, the stops still
        needed for fuel or tyres are taken off the projection at that cost,
        unless pit stops were planned when the session was set up. the fuel in
        the tank is needed to know how many fuel stops that is.
        """
        stored = self.store.laps(self.session_id)
        sets = self.store.tyre_sets(self.session_id)
        stops = self.store.pit_stops(self.session_id)
        counted = tyre_rules.pace_laps(stored, sets, stops)
        summary = pace_calc.summarise(counted, self.config.rolling_window)

        # recent laps on the compound now fitted say more about the laps to come
        # than recent laps on whatever was fitted before
        on_now = tyre_rules.fitted(sets, *lap_in_progress(self.store, self.session_id))
        chosen_from, on_compound = summary, False
        if on_now is not None and mode == pace_calc.ROLLING:
            same = [l for l in counted
                    if (f := tyre_rules.fitted(sets, l.run, l.lap_number)) is not None
                    and f.compound == on_now.compound]
            on_tyres = pace_calc.summarise(same, self.config.rolling_window)
            if on_tyres.eligible_laps:
                chosen_from, on_compound = on_tyres, True
        choice = pace_calc.choose(chosen_from, mode, self.config.expected_lap_ms, manual_pace_ms)
        remaining = self.clock.remaining_ms()
        current = None
        if packet_id is not None and self.clock.status == RUNNING:
            ticks = self.laps.current_lap_ticks(packet_id)
            if ticks is not None:
                # the game times a lap on the same clock as the session
                current = int(ticks * Fraction(1001, 60) * self.clock.rate)

        # a timed race is over once a lap has been completed after the time ran out
        duration = self.config.duration_ms
        finished = any(l.completed_elapsed_ms is not None
                       and self.clock.scale(l.completed_elapsed_ms) >= duration for l in stored)

        prediction = fewest = most = None
        pits, stops_included, refuel_ms = (), 0, 0
        loss, refuel_lps, _ = self.stop_model()
        if remaining is not None and choice.pace_ms is not None and not finished:
            pits = self.config.planned_pit_losses_ms[len(stops):]
            if current is not None:
                state = RaceState(remaining, len(stored), current)
                prediction = predict(state, choice.pace_ms, pits)
                if not self.config.planned_pit_losses_ms and loss is not None:
                    # the fewest stops that are still enough once their own cost is counted
                    for stops_included in range(MAX_STOPS_ASSUMED + 1):
                        refuel_ms = 0
                        # the fuel still to go in depends on the laps left, and so on the
                        # time the refuelling takes; a few rounds settle it
                        for _ in range(4):
                            each = round(loss) + (refuel_ms // stops_included
                                                  if stops_included else 0)
                            pits = (each,) * stops_included
                            prediction = predict(state, choice.pace_ms, pits)
                            stint = self._stint(True, prediction.race_additional_laps,
                                                fuel_level, fuel_capacity)
                            short = stint.fuel.short_by if stint.fuel is not None else None
                            settled = refuel_ms
                            refuel_ms = (round(short / refuel_lps * 1000)
                                         if stops_included and refuel_lps and short else 0)
                            if refuel_ms == settled:
                                break
                        if stint.stops_needed is None or stint.stops_needed <= stops_included:
                            break
                slow, fast = choice.pace_ms, choice.pace_ms
                if choice.source == pace_calc.ROLLING:
                    slow, fast = chosen_from.rolling_slowest_ms, chosen_from.rolling_fastest_ms
                fewest, most = pace_range(state, fast, slow, pits)
            else:
                # lap progress unknown: it has either just begun or is about to end
                fewest = predict(RaceState(remaining, len(stored), 0), choice.pace_ms, pits)
                most = predict(RaceState(remaining, len(stored), int(choice.pace_ms)),
                               choice.pace_ms, pits)

        return Outlook(
            status=self.clock.status,
            elapsed_ms=self.clock.elapsed_ms(),
            remaining_ms=remaining,
            completed_laps=len(stored),
            current_lap_elapsed_ms=current,
            pace=summary,
            choice=choice,
            prediction=prediction,
            fewest=fewest,
            most=most,
            finished=finished,
            clock_mode=self.clock_mode,
            compound=None if on_now is None else on_now.compound,
            pace_on_compound=on_compound,
            pits=tuple(pits),
            stops_included=stops_included,
            stop_loss_ms=loss,
            refuel_ms=refuel_ms if stops_included else 0,
        )

    def stop_losses(self) -> dict[tuple[int, int], Fraction | None]:
        """time lost at each pit stop known of, keyed by run and the first lap after the stop."""
        sets = self.store.tyre_sets(self.session_id)
        stops = self.store.pit_stops(self.session_id)
        counted = tyre_rules.pace_laps(self.store.laps(self.session_id), sets, stops)
        return {(run, lap): stop_loss(counted, run, lap)
                for run, lap in sorted(tyre_rules.stop_first_laps(sets, stops))}

    def stop_loss_ms(self) -> Fraction | None:
        """what a stop has cost on average in this session; None until one has been measured."""
        measured = [loss for loss in self.stop_losses().values() if loss is not None and loss > 0]
        return sum(measured) / len(measured) if measured else None

    @property
    def settings(self) -> RaceSettings:
        return parse_settings(self.store.session(self.session_id).race_settings)

    def set_settings(self, entered: dict) -> RaceSettings:
        settings = parse_settings(entered)
        self.store.set_race_settings(self.session_id, settings.as_dict(),
                                     self.clock.real_elapsed_ms())
        return settings

    def stop_model(self) -> tuple[Fraction | None, float | None, bool]:
        """what a stop costs before refuelling, the refuelling rate, and whether the cost is measured.

        a stop seen in telemetry gives the time its refuelling took, which is
        taken off its cost to leave the part every stop has. a stop known only
        from a tyre entry cannot be split, so its whole cost is used. until a
        stop has been measured, the figures entered as race settings stand in.
        """
        seen = {(s.run, s.lap_number): s.detail or {}
                for s in self.store.pit_stops(self.session_id)
                if s.source == tyre_rules.TELEMETRY}
        bases, rates = [], []
        for stop, loss in self.stop_losses().items():
            detail = seen.get(stop, {})
            fuel_seconds = detail.get("fuel_seconds") or 0
            if detail.get("fuel_added") and fuel_seconds:
                rates.append(detail["fuel_added"] / fuel_seconds)
            if loss is not None and loss - round(fuel_seconds * 1000) > 0:
                bases.append(loss - round(fuel_seconds * 1000))
        settings = self.settings
        base = sum(bases) / len(bases) if bases else settings.stop_loss_ms
        rate = sum(rates) / len(rates) if rates else settings.refuel_lps
        return base, rate, bool(bases)

    def stint(self, outlook: Outlook, fuel_level: float | None,
              fuel_capacity: float | None) -> StintOutlook:
        """fuel range, tyre life and the next stop, given the outlook and the fuel in the tank."""
        racing = outlook.status == RUNNING and not outlook.finished
        laps_to_go = None
        if racing and outlook.prediction is not None:
            laps_to_go = outlook.prediction.race_additional_laps
        return self._stint(racing, laps_to_go, fuel_level, fuel_capacity)

    def _stint(self, racing: bool, laps_to_go: int | None, fuel_level: float | None,
               fuel_capacity: float | None) -> StintOutlook:
        stored = self.store.laps(self.session_id)
        sets = self.store.tyre_sets(self.session_id)
        stops = self.store.pit_stops(self.session_id)
        run, current = lap_in_progress(self.store, self.session_id)
        final_lap = None if laps_to_go is None else current + laps_to_go - 1

        counted = tyre_rules.pace_laps(stored, sets, stops)
        use = fuel_use([FuelLap(l.run, l.lap_number, s.fuel_level, l.kind, l.excluded)
                        for l, s in zip(counted, stored)], self.config.rolling_window)
        fuel = None
        if racing and fuel_level is not None:
            fuel = fuel_range(fuel_level, fuel_capacity or 0.0, use.per_lap, current,
                              self.lap_fraction(), laps_to_go)

        on_now = tyre_rules.fitted(sets, run, current)
        life = tyres = None
        previous = ()
        if on_now is not None:
            life = self.store.session(self.session_id).tyre_life.get(on_now.compound)
            in_run = [s for s in tyre_rules.summarise_sets(sets, stored, stops)
                      if s.tyre_set.run == run]
            previous = tuple(s.laps for s in in_run if s.tyre_set.compound == on_now.compound
                             and s.tyre_set.from_lap < on_now.from_lap)
            if life is not None and racing:
                tyres = tyre_range(on_now.from_lap, life, current, final_lap)

        # the race's own rules: compounds that have to be used, and a minimum of stops
        settings = self.settings
        fitted_so_far = {s.compound for s in sets if s.run == run and s.from_lap <= current}
        required_left = None
        if fitted_so_far or not settings.required_tyres:
            required_left = tuple(c for c in settings.required_tyres if c not in fitted_so_far)
        made = len({lap for stop_run, lap in tyre_rules.stop_first_laps(sets, stops)
                    if stop_run == run and lap <= current})
        min_left = max(0, settings.min_pit_stops - made)

        stop = None
        if racing:
            stop = next_stop(None if fuel is None else fuel.last_lap,
                             None if tyres is None else tyres.last_lap, final_lap,
                             max(len(required_left or ()), min_left))

        needed = [n for n in (None if fuel is None else fuel.stops,
                              None if tyres is None else tyres.stops) if n is not None]
        if racing and required_left:
            needed.append(len(required_left))
        if racing and settings.min_pit_stops:
            needed.append(min_left)
        return StintOutlook(current, final_lap, use, fuel, life, tyres, previous, stop,
                            max(needed) if needed else None, required_left, made, min_left)
