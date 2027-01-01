"""ties the clock, lap tracker, car and track identification and storage together.

a new session is armed, not running. its clock starts by itself on the packet
in which the game's lap counter goes from 0 to 1, which is the start of lap 1.
laps are recorded only while the clock is running, and everything needed to
carry on after a restart is written to storage as it happens.

a session armed with the game already past lap 1 joins it: a race at the next
lap it sees begin, practice and qualifying as soon as the car has been on the
road for a moment. only packets with the car on the road count for anything:
before a race the game shows the car driving itself round, lap counter and
all, and says so only by leaving that flag clear.

two time bases are in play. times written to storage are real milliseconds
since the start. times shown and used for projections are on the game's
clock, which in a single-player race runs 0.1% slower; which one applies is
worked out from the first clean lap (tracking/clockrate.py).
"""

import time
from dataclasses import dataclass, replace
from fractions import Fraction
from functools import lru_cache
from typing import Callable

from gt7endurance import catalog
from gt7endurance.calc import pace as pace_calc
from gt7endurance.calc.pace import PaceChoice, PaceLap, PaceSummary
from gt7endurance.calc.prediction import Prediction, RaceState, predict, predict_laps
from gt7endurance.calc.scenarios import pace_range
from gt7endurance.calc.stops import (
    FuelLap, FuelRange, FuelUse, NextStop, StopFuel, TyreRange, fuel_range, fuel_use, next_stop,
    stop_fuel, stop_loss, tyre_range,
)
from gt7endurance.sectors.map import SectorMap, slugify
from gt7endurance.storage.store import PRACTICE, QUALIFYING, RACE, SessionConfig, Store
from gt7endurance.telemetry.pipeline import TelemetrySample
from gt7endurance.tracking import clockrate
from gt7endurance.tracking import layout as track_layout
from gt7endurance.tracking.delta import LiveDelta, ReferenceLap, began_at, same_road
from gt7endurance.tracking.clock import ENDED, NOT_STARTED, RUNNING, SessionClock, wall_clock_ms
from gt7endurance.tracking.laps import KIND_START, LapEvent, LapTracker, TrackerState
from gt7endurance.calc.stint import StintDelta, StintLap, stint_delta, suggested_life
from gt7endurance.tracking.line import TICK_S, RacingLine, SectorTimer
from gt7endurance.tracking.line import LOST_M, STEP, most_of_a_lap_of
from gt7endurance.tracking.roads import KnownRoad, RoadFinder
from gt7endurance.tracking.line import same_road as one_road
from gt7endurance.tracking.pits import PitDetector, PitLane, PitService, PitVisit
from gt7endurance.tracking.progress import LapProgress
from gt7endurance.tracking import weather as weather_rules
from gt7endurance.tracking.settings import (
    LOBBY_CONDITIONS, SURFACE, RaceSettings, parse as parse_settings, parse_setup,
)
from gt7endurance.tracking.beside import Beside
from gt7endurance.tracking.offroad import OffRoad
from gt7endurance.tracking.trace import TraceRecorder
from gt7endurance.tracking.track import TrackDetector
from gt7endurance.tracking import tyres as tyre_rules
from gt7endurance.tracking.tyres import TyreAccumulator

@lru_cache(maxsize=None)
def calibrated_layouts() -> SectorMap | None:
    """the layouts whose own sectors are known; None if the map cannot be read."""
    try:
        return SectorMap.load()
    except (OSError, ValueError, KeyError):
        return None


@lru_cache(maxsize=None)
def calibrated_roads() -> tuple[KnownRoad, ...]:
    """the reference line of every layout with a sector map, as a road to be found on."""
    layouts = calibrated_layouts()
    if layouts is None:
        return ()
    ids = {slugify(track.name): track.id for track in catalog.tracks().values()}
    return tuple(KnownRoad.of(ids[layout.slug], None, [(x, z) for x, _, z in layout.line],
                              [y for _, y, _ in layout.line])
                 for layout in layouts if layout.slug in ids)


def other_layouts_there(track_id: int) -> set[int]:
    """the other layouts of a track's venue that are not simply it the other way round."""
    tracks = catalog.tracks()
    track = tracks[track_id]

    def road(name: str) -> str:
        return name.removesuffix(" Reverse")

    return {other.id for other in tracks.values()
            if other.venue == track.venue and other.id != track_id
            and road(other.name) != road(track.name)}


GAP_EVENT_PACKETS = 60
SILENCE_EVENT_NS = 1_000_000_000
# the wall clock this far ahead of the monotonic one, with packets missing for as long, is sleep
ASLEEP_MS = 2_000
TOUCH_INTERVAL_NS = 5_000_000_000

BY_THE_DRIVER = "said by the driver"
START_ON_LAP_COUNTER = "lap_counter_0_to_1"
START_MANUAL = "manual"
START_UNDER_WAY = "joined_under_way"
# how lap 1 began, told apart by what the car did before it. standing: on a grid, where the
# lap counter goes to 1 a second after the lights with the car a few metres on (4.3 and
# 4.7 m in the two recorded; a pit box 28 m short of where lap 1 begins was once taken for
# one). from the pits: it stood, then drove further than that with the game's lap clock not
# running. rolling: anything else, the car moving when lap 1 began
STANDING, ROLLING, FROM_PITS = "standing", "rolling", "from the pits"
# why a session follows another by itself, where what it follows was not its own race
RACE_OVER, ANOTHER_CAR, CAR_CHANGED = "race over", "warm-up in another car", "another car"
ANOTHER_TRACK = "another track"
WARM_UP_OVER = "race after a warm-up"
AFTER_A_RACE = (RACE_OVER, ANOTHER_CAR, CAR_CHANGED, ANOTHER_TRACK)
# a session's laps have a racing line. this far from it for this many packets, five seconds,
# out of the pit lane, the car is on another road: the room has moved
ELSEWHERE_PACKETS = 300
# how a track was named before a lap had been driven to bear it out
CARRIED, ROAD_SO_FAR = "carried", "road so far"
# the game's own laps behind a menu end with a packet or two marked as the driver's, the lap
# counter still theirs, before his car is loaded. a counter that ran on while the car was not
# his is believed once he has been on the road this long
MENU_LAPS_PACKETS = 30
GRID_STOOD_PACKETS = 60
GRID_MOVED_M = 12.0
# where the game puts the car down with the lap counter at 0: this near the road the laps
# were on it is a grid, or the place a rolling start sets off from. of two evenings in
# lobbies the furthest of those was 6.9 m from it and the nearest pit box 10.6 m
GRID_FROM_ROAD_M, GRID_HEIGHT_M = 8.0, 5.0
# a lap that ends faster than this did not end in the pit lane
OUT_OF_THE_PITS_MPS = 30.0
# a race whose car has been off the road for this long has been left, not blinked at
LEFT_THE_RACE_NS = 2_000_000_000
# how much longer than the packets counted a race's lap 1 has to be, by the game's time for
# it, to say the game began timing before the lap counter moved; and the most that is believed
EARLY_START_MS = (300, 30_000)
# practice and qualifying join a run in progress once the car has been on the road, on the
# same lap, for this many packets: the game shows it there for a packet or two between menus
JOIN_STEADY_PACKETS = 60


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
    # dry or wet, where the weather or the driver has said, and whether the pace above is
    # from laps on a track like that
    surface: str | None = None
    pace_on_surface: bool = False
    # time taken off the projection for pit stops still to come
    pits: tuple[int, ...] = ()
    # how many of those are stops the tracker worked out are needed
    stops_included: int = 0
    # what one of them is taken to cost before refuelling, and the refuelling on top in all
    stop_loss_ms: Fraction | None = None
    refuel_ms: int = 0
    # a race of a set number of laps: how many, and the projected time to the flag. in such a
    # race remaining_ms is None, since no clock is counting down
    race_laps: int | None = None
    time_to_flag_ms: int | None = None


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


@dataclass(frozen=True)
class StopNow:
    """what to do at the stop being made, or at one made at the end of this lap."""

    # the car is in the pits for it: the panel is up unasked
    open: bool
    fuel: StopFuel | None
    # what the fuel rests on, held from the way in so that it stands still in the pits
    per_lap: float | None
    # compounds to fit and why, by tracking/tyres.py
    fit: tuple[str, ...]
    why: str
    # the tyres entered, or taken to have gone on, for this stop; and the lap they count from
    chosen: object | None
    from_lap: int
    # what new tyres will be taken to be with nothing said, and why
    taken: tuple[str, str] | None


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
# further than this from the racing line, and slower than this share of the line's own
# speed there, for this many packets, is an excursion and not just another line
OFF_LINE_M = 8.0
OFF_LINE_SPEED = 0.85
OFF_LINE_PACKETS = 30


@dataclass(frozen=True)
class Stint:
    """the laps run on one set of tyres, and how lap time has moved over them."""

    run: int
    from_lap: int
    compound: str | None
    tyre_set_id: int | None
    current: bool
    delta: StintDelta
    # the laps themselves, as stored
    laps: tuple = ()
    # the first lap of the stint after it in the same run; None when it is the run's last
    until: int | None = None


class SessionTracker:
    def __init__(self, store: Store, session_id: int, clock: SessionClock, laps: LapTracker):
        self.store = store
        self.session_id = session_id
        self.clock = clock
        self.laps = laps
        self.on_lap: Callable[[LapEvent], None] | None = None
        self.on_change: Callable[[str], None] | None = None
        # a race that is running finds the game back on a grid: the race was restarted, or
        # another has begun. whoever drives the tracker decides what follows; until it has,
        # nothing more is taken in. left unset, the laps that follow are a new run as before
        self.on_new_grid: Callable[["SessionTracker", TelemetrySample], None] | None = None
        # laps before a race that turn into the race: lap 1 begins from a grid while the
        # session is a warm-up. the packet is handed on, since the race starts on it
        self.on_race_start: Callable[["SessionTracker", TelemetrySample], None] | None = None
        self.superseded = False

        # a lap the driver has said is the one to beat: the lap, its path, its session, and
        # whether it has been seen to be on the road driven here
        self._chosen: tuple | None = None
        self._beside: Beside | None = None
        self._beside_of = None
        self._chosen_proven = False
        self.reference_chosen = False
        self.reference_session = None
        # the compound the lap to beat is looked for on, and whether laps that could have
        # been it were left aside for being on another
        self.beat_on: str | None = None
        self.beat_elsewhere = False
        # dry or wet, as the lap to beat has to have been; None while nothing says which
        self.beat_surface: str | None = None
        # the surface the block of custom weather last looked at makes the track
        self._block_surface: str | None = None

        session = store.session(session_id)
        self.config = session.config
        self.car_code = session.car_code
        self.track_id = session.track_id
        self._fuel_capacity = session.fuel_capacity
        self.clock_mode = session.clock_mode
        self.clock.rate = clockrate.rate(session.clock_mode)
        self._track_detector = TrackDetector() if session.track_id is None else None
        # the session a track was carried from, until a lap driven here has borne it out
        self._track_carried_from = None
        named = store.last_event(session_id, "track_identified")
        if session.track_id is not None and named is not None \
                and named.payload.get("by") in (CARRIED, ROAD_SO_FAR) \
                and store.last_event(session_id, "track_confirmed") is None:
            # picked up again before that lap was driven
            self._track_detector = TrackDetector()
            self._track_carried_from = named.payload.get("from_session") or 0
        # the roads the car may be on, while the track has no name and no lap is done
        self._road_finder: RoadFinder | None = None
        self._roads_tried = session.track_id is not None
        # packets in a row a long way from this session's racing line, and whether that
        # has been taken for another track
        self._elsewhere = 0
        self.another_track = False
        self._tyres = TyreAccumulator()
        self._progress = LapProgress()
        # time with all four wheels off the road on the lap in progress, and whether they are
        self._off_road = OffRoad()
        self._wheels_off = False
        self._pits = PitDetector()
        if clock.status == RUNNING:
            # picked up partway through: fuel above the last level stored means a stop was missed
            self._pits.resumed(self._fuel_last_known(session), session.tracker.lap_count)
        self._lane = PitLane()
        # this visit to the pits: the car has stood in its box, and has then driven off
        self._stood_in_pits = self._driven_off = False
        self._stop_per_lap: float | None = None
        self.sector_map = calibrated_layouts()
        self._line = RacingLine.from_dict(session.racing_line) if session.racing_line else None
        self._sectors = None
        if self._line is not None:
            self._sectors = SectorTimer(self._line)
            self._sectors.lap_started(None)
        # the latest packet's id and the game's clock for the lap in progress, where it sends one
        self._lap_clock: tuple[int, int | None] = (-1, None)
        self._has_lap_clock = False
        # packets in a lap 1 that the game was found to have begun timing before the lap
        # counter moved, by that lap's time alone; kept until the clock's rate is known
        self._early_lap_ticks: int | None = None
        # every packet of the lap in progress, and the lap it is being set against
        self._recorder = TraceRecorder()
        self._reference_lap = None
        self._live: LiveDelta | None = None
        self._behind_ticks: float | None = None
        # where the lap in progress began, and how far into the reference lap that is
        self._lap_origin: tuple | None = None
        self._lap_origin_of: int | None = None
        self._lap_began: tuple | None = None
        chosen = self.store.last_event(self.session_id, "reference_chosen")
        if chosen is not None and chosen.payload.get("lap_id") is not None:
            try:
                self._take_as_reference(chosen.payload["lap_id"])
            except ValueError:
                # the lap has gone, or cannot be read any more: the fastest lap it is
                pass
        if clock.status == RUNNING:
            self._choose_reference()
        # the packets of the lap in progress, kept until there is a racing line
        self._trace: list | None = None
        self._trace_start: int | None = None
        self._line_index: int | None = None
        self._off_run = 0
        # while armed, the last lap count seen is persisted so that a restart
        # between "on the grid" and "lap 1" still starts the clock
        self._armed_lap_count = session.tracker.lap_count if clock.status == NOT_STARTED else None
        self._armed_watching = False
        # packets in a row with the car on the road and the lap counter unchanged, while armed
        self._armed_steady = 0
        self._on_road = True
        # laps driven with no race on: in the room between a night's races, or anywhere the
        # game has said no distance and the driver has given none. recorded like any laps,
        # with nothing counted down, and left behind when a race begins
        taken = store.last_event(session_id, "taken_as")
        self.warm_up = taken is not None and taken.payload.get("what") == "warm_up" \
            and clock.status != NOT_STARTED
        # how lap 1 began, standing or rolling; None when it was not seen
        self.start_kind = None
        # what the car has done with the lap counter at 0: for telling a grid from a pit exit
        self._stood = self._last_stood = 0
        self._moved_m = 0.0
        # the car was seen being put on the road, so what it has done since is all it has done
        self._arrived = False
        # the game's lap clock was running on the last packet with the lap counter at 0: a
        # race is on before the car has reached the line
        self._clock_at_0 = False
        # put down on the road itself with the lap counter at 0: a race is forming
        self.on_grid = False
        self._just_put_down = False
        # the road the laps here were on, until there is a racing line to say it better
        self._road_driven: RacingLine | None = None
        # when the car was last taken off the road, and the latest packet since; None on it
        self._off_road_ns: tuple[int, int] | None = None
        # packets still to be seen before the lap counter is taken to be the driver's again
        self._menu_laps = 0
        self._read_what_it_follows()
        started = store.last_event(session_id, "session_started")
        # the lap the session joined on, when it did not see the start; else None
        self.joined_on_lap = None
        if started is not None and clock.status != NOT_STARTED:
            self.start_kind = started.payload.get("start")
            if started.payload.get("trigger") == START_UNDER_WAY:
                self.joined_on_lap = started.payload.get("lap_count")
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

    @classmethod
    def view(cls, store: Store, session_id: int) -> "SessionTracker":
        """a session as stored, to read what it found. it takes in nothing and changes nothing."""
        session = store.session(session_id)
        return cls(store, session.id, SessionClock(session.clock), LapTracker(session.tracker))

    def _fuel_last_known(self, session) -> float | None:
        """the fuel level at the end of the last lap stored, if nothing is known to have gone in since."""
        laps = [lap for lap in self.store.laps(self.session_id) if lap.run == session.tracker.run]
        if not laps or laps[-1].fuel_level is None:
            return None
        if any(stop.source == tyre_rules.TELEMETRY and stop.run == laps[-1].run
               and (stop.lap_number or 0) > laps[-1].lap_number
               for stop in self.store.pit_stops(self.session_id)):
            return None
        return laps[-1].fuel_level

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
        self._recorder.lost()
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
        taken = tyre_rules.fitted(self.store.tyre_sets(self.session_id), run, current)
        if taken is not None and taken.assumed is not None and taken.from_lap >= current - 1 \
                and taken.from_lap > 1:
            # tyres seen to go on a lap ago at most and taken to be a compound: a pick now
            # says what they are, and is not another change
            return taken.from_lap
        lap = tyre_rules.lap_for_new_tyres(current, self.lap_fraction())
        waiting = [s.from_lap for s in self.store.tyre_sets(self.session_id)
                   if s.run == run and s.from_lap > lap]
        return max(waiting, default=lap)

    def between_runs(self) -> bool:
        """laps with no race on: a run is over and the next has not begun.

        the game's lap counter is back at 0 after a run of more than its lap out
        of the pits, or the car has left the road after one. tyres picked now
        are the ones going on for the next run, not a change to the run behind.
        """
        if self.racing or self.clock.status != RUNNING:
            return False
        state = self.laps.state
        back_in = state.reset_from is not None and state.reset_from > 1 and state.lap_count == 0
        return back_in or (not self._on_road and (state.lap_count or 0) >= 2)

    def set_tyres(self, compound: str, from_lap: int | None = None) -> int:
        """enter the tyres on the car, from the lap a pit stop now would put them on."""
        if from_lap is None and self.between_runs():
            if compound not in tyre_rules.COMPOUNDS:
                raise ValueError(f"compound must be one of {', '.join(tyre_rules.COMPOUNDS)}")
            return self.store.set_tyres(self.session_id, self.laps.state.run + 1, 1, compound,
                                        self.clock.real_elapsed_ms())
        if from_lap is None:
            from_lap = self.lap_for_new_tyres()
        return set_tyres(self.store, self.session_id, compound, from_lap,
                         self.clock.real_elapsed_ms())

    def tyres_asked_about(self) -> dict | None:
        """the tyre change the driver is being asked about, if there is one.

        tyres seen to go on that the rules do not settle: taken to be what came
        off until the driver says, or, with nothing known of what came off, taken
        to be nothing for the lap of the change and the one after.
        """
        run, current = lap_in_progress(self.store, self.session_id)
        on = tyre_rules.fitted(self.store.tyre_sets(self.session_id), run, current)
        if on is not None and on.assumed == tyre_rules.SAME:
            return {"from_lap": on.from_lap, "tyre_set_id": on.id, "compound": on.compound}
        seen = self.unassigned_tyre_change()
        return None if seen is None else {"from_lap": seen, "tyre_set_id": None, "compound": None}

    def leave_tyres(self) -> None:
        """the driver lets the tyres stand as they were taken to be, unconfirmed."""
        asked = self.tyres_asked_about()
        if asked is None or asked["tyre_set_id"] is None:
            raise ValueError("no tyres are waiting to be confirmed")
        self.store.leave_tyres_assumed(asked["tyre_set_id"], tyre_rules.LEFT,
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

    def end(self, at_wall_ms: int | None = None) -> None:
        self.clock.end(at_wall_ms)
        self.store.save_clock(self.session_id, self.clock.state, "session_ended",
                              self.clock.real_elapsed_ms())

    def _started(self, trigger: str, packet_id: int | None, observed: bool,
                 extra: dict | None = None) -> None:
        self.store.save_tracker(self.session_id, self.laps.state)
        self.store.save_clock(self.session_id, self.clock.state, "session_started", 0, {
            "trigger": trigger, "packet_id": packet_id, "transition_observed": observed,
            **(extra or {})})
        self._notify("session clock started")
        self._assume_tyres(self.laps.state.run, 1, 0)

    # telemetry

    def on_sample(self, sample: TelemetrySample) -> None:
        if self.superseded:
            return
        self._lap_clock = (sample.packet.packet_id, sample.packet.lap_clock_ms)
        self._has_lap_clock = sample.packet.has_lap_clock
        if not sample.packet.car_on_track:
            # a menu's demonstration lap or a replay: the lap counter runs, the car is not his
            since = sample.received_ns if self._off_road_ns is None else self._off_road_ns[0]
            self._off_road_ns = since, sample.received_ns
            if sample.packet.lap_count != self.laps.lap_count:
                self._menu_laps = MENU_LAPS_PACKETS
            self._off_the_road()
            return
        if self._menu_laps and sample.packet.lap_count > 0:
            self._menu_laps -= 1
            return
        self._menu_laps = 0
        self._on_road = True
        self._off_road_ns = None
        self._note_motion(sample)
        packet = sample.packet
        if self.clock.status == RUNNING and self.on_new_grid is not None \
                and self.car_code is not None and 0 < packet.car_code != self.car_code:
            # another car. what is recorded here was driven in the first one and stays under
            # its name: whatever is driven in this one is another session's
            self.superseded = True
            self.on_new_grid(self, sample)
            return
        if self.clock.status == RUNNING and self.config.mode == RACE:
            was = self.laps.lap_count or 0
            # a race finds itself back on a grid; a warm-up finds a grid, by the distance the
            # game gives or, in a timed race, by where it has put the car, or is back in the
            # pits with no lap to show for the run.
            # either way what follows is not this session's, or not this start's
            if self.on_new_grid is not None and packet.lap_count == 0 \
                    and ((was >= 1 and not self.warm_up)
                         or (self.warm_up and (packet.total_laps > 0 or self.on_grid))
                         or (self.warm_up and was >= 1 and self.laps.run == 1
                             and not self.store.laps(self.session_id))):
                # before anything is read from the packet: it belongs to whatever comes next
                self.superseded = True
                self.on_new_grid(self, sample)
                return
            # a warm-up whose next lap 1 begins as a race does: a race with no distance
            # given, starting on this packet
            if self.warm_up and self.on_race_start is not None and was == 0 \
                    and packet.lap_count == 1 and self._race_begins(packet, self._start_kind(packet)):
                self.superseded = True
                self.on_race_start(self, sample)
                return
        if self.racing:
            self._read_race_length(sample.packet)
        if self.clock.status == NOT_STARTED:
            self._identify(sample, None)
            if not self._watch_for_start(sample):
                return
        if self.clock.status != RUNNING:
            return

        slept_ms = self._slept_ms(sample)
        elapsed_ms = self.clock.real_elapsed_ms(sample.received_ns)
        if slept_ms:
            self.store.log_event(self.session_id, "computer_slept", {
                "asleep_ms": slept_ms, "missed_packets": sample.missed_before,
                "packet_id": sample.packet.packet_id}, elapsed_ms)
            self._notify(f"this computer was asleep for {slept_ms / 1000:.0f} s; the session "
                         f"clock has been moved on by that")
        self._log_interruptions(sample, elapsed_ms)
        self._identify(sample, elapsed_ms)

        before = self.laps.state
        laps = self.laps.process(sample)
        after = self.laps.state
        if laps and self._began_before_the_line(laps[0], elapsed_ms):
            elapsed_ms = self.clock.real_elapsed_ms(sample.received_ns)
        if after.run != before.run:
            self.store.log_event(self.session_id, "game_session_restarted", {
                "run": after.run, "packet_id": sample.packet.packet_id}, elapsed_ms)
            self._carry_tyres(before.run, after.run, elapsed_ms)
        if laps:
            off_road = {laps[0].lap_number: self._off_road.ms()} if len(laps) == 1 else {}
            self._off_road = OffRoad(whole=laps[-1].boundary_observed)
            # tyre figures belong to a lap only when that one lap was the whole of what was seen
            tyres = self._tyres.take(complete=laps[-1].ticks is not None)
            tyre_temps = {laps[0].lap_number: tyres.as_dict()} if len(laps) == 1 and tyres else {}
            sectors = self._finish_sectors(laps, sample, elapsed_ms)
            # a trace belongs to a lap on the same terms as its tyre figures
            trace = self._recorder.take()
            traces = {laps[0].lap_number: trace} \
                if trace is not None and len(laps) == 1 and laps[0].ticks is not None else {}
            p = sample.packet
            place = (p.pre_race_position, p.pre_race_car_count) \
                if p.pre_race_position > 0 and p.pre_race_car_count > 0 else None
            rejected = self.store.record_laps(self.session_id, laps, elapsed_ms, after, tyre_temps,
                                              sectors, traces, place, off_road)
            self._behind_ticks = None
            if laps[-1].boundary_observed:
                self._progress.lap_completed(whole=len(laps) == 1 and laps[0].ticks is not None)
                self._recorder.lap_started(sample.packet.packet_id)
            else:
                self._progress.lost()
                self._recorder.lost()
            self._calibrate_clock(laps, elapsed_ms)
            self._weather_moves_on(laps, elapsed_ms)
            self._choose_reference(traces)
            # a lap is done: what names the track now is the lap
            self._road_finder, self._roads_tried = None, True
            if self._live is not None:
                self._live.lap_started() if laps[-1].boundary_observed else self._live.lost()
            if self.on_lap is not None:
                for lap in laps:
                    if lap not in rejected:
                        self.on_lap(lap)
        elif after != before:
            self.store.save_tracker(self.session_id, after)
            self._off_road = OffRoad()
            self._tyres.reset()
            self._progress.lost()
            self._recorder.lost()
            self._behind_ticks = None
            if self._live is not None:
                self._live.lost()
            self._trace = None
            if self._sectors is not None:
                self._sectors.lap_started(None)
        if sample.packet.lap_count >= 1 and not sample.packet.paused and not sample.packet.loading:
            self._tyres.add(sample.packet.tyre_temps)
            self._progress.add(sample.packet.speed_mps, 1 + sample.missed_before)
            self._wheels_off = self._off_road.feed(sample.packet.surfaces)
            self._recorder.add(sample.packet)
            self._follow_reference(sample)
        service = self._pits.process(sample)
        if service is not None:
            self._record_stop(service, elapsed_ms)
        self._follow_line(sample, elapsed_ms)
        if self.superseded:
            return
        self._follow_roads(sample, elapsed_ms)

        if self._last_touch_ns is None or sample.received_ns - self._last_touch_ns >= TOUCH_INTERVAL_NS:
            self.store.touch(self.session_id)
            self._last_touch_ns = sample.received_ns

    @property
    def in_pit(self) -> bool:
        """true from where the car leaves the track for the pits to where it rejoins."""
        return self._lane.in_pit

    def _watch_the_box(self, speed_mps: float, in_pit: bool) -> None:
        if not in_pit:
            self._stood_in_pits = self._driven_off = False
        elif speed_mps < 0.5:
            self._stood_in_pits = True
        elif self._stood_in_pits and speed_mps > OUT_OF_THE_PITS_MPS:
            self._driven_off = True

    @property
    def at_a_stop(self) -> bool:
        """in the pits, from the way in until the car is driven off at speed. the pit lane is
        left later than that: only back on the racing line is it known to be behind."""
        return self.in_pit and not self._driven_off and self.clock.status == RUNNING \
            and self.racing

    @property
    def racing_line(self) -> RacingLine | None:
        return self._line

    def _finish_sectors(self, laps: list[LapEvent], sample: TelemetrySample,
                        elapsed_ms: int) -> dict:
        """sector times for a lap that has just ended, keyed by lap number."""
        packet_id = sample.packet.packet_id
        whole = len(laps) == 1 and laps[0].boundary_observed
        if self._sectors is not None:
            if not whole:
                self._sectors.lap_started(None)
                return {}
            timed = self._sectors.lap_completed(packet_id)
            return {} if timed is None else {laps[0].lap_number: timed.as_dict()}

        # no racing line yet: the first lap seen whole, with no visit to the pits, becomes it
        trace, start = self._trace, self._trace_start
        self._trace, self._trace_start = ([], packet_id) if laps[-1].boundary_observed else (None, None)
        path = [(x, z, v) for _, x, z, v, _ in trace or ()]
        if path and path[-1][2] > OUT_OF_THE_PITS_MPS:
            self._road_driven = RacingLine(points=tuple(path[::STEP]), gates=(), heights=tuple(
                y for *_, y in trace[::STEP]))
        if not whole or laps[0].ticks is None or not trace or start is None:
            self._read_a_lap_of_the_road(path, elapsed_ms)
            return {}
        try:
            try:
                self._line = RacingLine.build(path, self._game_splits(trace, elapsed_ms))
            except ValueError:
                # the game's boundaries could not be placed on this lap: the tracker's own gates
                self._line = RacingLine.build(path)
        except ValueError:
            self._read_a_lap_of_the_road(path, elapsed_ms)
            return {}
        self._line = replace(self._line, heights=tuple(round(y, 2) for *_, y in trace[::STEP]))
        self.store.set_racing_line(self.session_id, self._line.as_dict(), laps[0].lap_number,
                                   elapsed_ms)
        self._read_the_road(elapsed_ms)
        self._trace = None
        self._sectors = SectorTimer(self._line)
        # the lap the line came from is timed against its own gates
        self._sectors.lap_started(start)
        for traced_id, x, z, _, _ in trace:
            self._sectors.feed(traced_id, x, z)
        timed = self._sectors.lap_completed(packet_id)
        if self._line.groups:
            self._notify(f"sectors: lap {laps[0].lap_number} is the racing line, the game's "
                         f"{len(self._line.groups)} sectors in {self._line.sectors} parts")
        else:
            self._notify(f"sectors: lap {laps[0].lap_number} is the racing line, "
                         f"{self._line.sectors} sectors")
        return {} if timed is None else {laps[0].lap_number: timed.as_dict()}

    def _game_splits(self, trace: list, elapsed_ms: int) -> tuple[float, ...]:
        """where on this lap the game's sector boundaries were crossed, as positions in the trace.

        empty when the layout is not calibrated, or the path cannot say which
        of several layouts it is. names the track when the lap settles it.
        """
        if self.sector_map is None:
            return ()
        points = [(x, y, z) for _, x, z, _, y in trace]
        found = track_layout.fits(self.sector_map, points)
        ids = {slugify(track.name): track.id for track in catalog.tracks().values()}
        if len(found) > 1:
            # layouts the path cannot tell apart: the one already named, if it is among them
            found = [item for item in found if ids.get(item.layout.slug) == self.track_id]
        if len(found) != 1:
            return ()
        layout, track_id = found[0].layout, ids.get(found[0].layout.slug)
        if track_id is not None and track_id == self.track_id \
                and self._track_carried_from is not None:
            self.store.log_event(self.session_id, "track_confirmed", {
                "track_id": track_id, "by": "path"}, elapsed_ms)
            self._track_detector = self._track_carried_from = None
        if track_id is not None and track_id != self.track_id:
            evidence = {"by": "path", "offset_m": round(found[0].offset_m, 2)}
            if self.track_id is not None:
                evidence["was"] = self.track_id
            self._set_track(track_id, evidence, elapsed_ms)
        return track_layout.crossings(layout, points)

    def _follow_line(self, sample: TelemetrySample, elapsed_ms: int) -> None:
        """where the car is against the racing line: pit lane, off the line, sector gates."""
        p = sample.packet
        if p.lap_count < 1 or p.paused:
            return
        x, _, z = p.position
        offset = index = None
        if self._line is not None:
            offset, index = self._line.locate(x, z, self._line_index)
            self._line_index = index
        was_in_pit = self._lane.in_pit
        self._watch_the_box(p.speed_mps, was_in_pit)
        visit = self._lane.process(sample, offset, index)
        if self._gone_elsewhere(sample, offset):
            return
        flags = []
        if self._lane.in_pit or was_in_pit:
            flags.append("pit")
            self._off_run = 0
            # a lap with a visit to the pits is no racing line
            self._trace, self._trace_start = None, None
        elif offset is not None and offset > OFF_LINE_M \
                and p.speed_mps < OFF_LINE_SPEED * self._line.speed_at(index):
            self._off_run += 1 + sample.missed_before
            if self._off_run >= OFF_LINE_PACKETS:
                flags.append("off")
        else:
            self._off_run = 0
        if self._wheels_off and "pit" not in flags:
            flags.append("off")
        if self._sectors is not None:
            self._sectors.feed(p.packet_id, x, z, flags)
        elif self._trace is not None:
            self._trace.append((p.packet_id, x, z, p.speed_mps, p.position[1]))
        if self._lane.in_pit and not was_in_pit:
            self._notify("in the pit lane")
        if visit is not None:
            self._record_visit(visit, elapsed_ms)

    def _gone_elsewhere(self, sample: TelemetrySample, offset: float | None) -> bool:
        """laps with no race on that have left the road this session's laps were on: the
        room has moved to another track, and what is driven there is another session's.
        a race is not looked at: it does not move, and nothing should end one by mistake."""
        far = offset is not None and offset > LOST_M and not self._lane.in_pit \
            and not sample.packet.loading
        self._elsewhere = self._elsewhere + 1 + sample.missed_before if far else 0
        if self._elsewhere < ELSEWHERE_PACKETS or self.on_new_grid is None \
                or self.racing:
            return False
        self.another_track = self.superseded = True
        self.on_new_grid(self, sample)
        return True

    def _follow_roads(self, sample: TelemetrySample, elapsed_ms: int) -> None:
        """with no track yet and the first lap under way: the road the car is on, if it
        is one driven before or one with a sector map. the end of the lap bears it out."""
        p = sample.packet
        if self.track_id is not None or self._roads_tried or p.lap_count < 1 or p.paused \
                or p.loading or self._lane.in_pit:
            return
        if self._road_finder is None:
            # only roads whose height is known: on the map alone, a straight of one track
            # can lie along another's for a kilometre
            self._road_finder = RoadFinder([*calibrated_roads(), *(
                KnownRoad.of(track_id, session_id, [(x, z) for x, z, *_ in points], heights)
                for track_id, session_id, points, heights in self.store.roads(self.session_id)
                if heights)])
        found = self._road_finder.feed(*p.position, 1 + sample.missed_before)
        if found is None:
            self._roads_tried = not self._road_finder.open
            return
        if not other_layouts_there(found.track_id) <= self._road_finder.tracks:
            # a layout of this venue whose road is not known cannot be ruled out: it may
            # share this stretch. the lap will say
            self._road_finder, self._roads_tried = None, True
            return
        # the detector has watched this lap from its start, and goes on to judge it
        detector = self._track_detector
        evidence = {"by": ROAD_SO_FAR}
        if found.session_id is not None:
            evidence["from_session"] = found.session_id
        self._set_track(found.track_id, evidence, elapsed_ms)
        self._track_detector, self._track_carried_from = detector, found.session_id or 0
        self._road_finder, self._roads_tried = None, True

    def _record_visit(self, visit: PitVisit, elapsed_ms: int) -> None:
        """a pass through the pit lane has ended: add it to its stop, or record a stop for it."""
        lane_ms = round((visit.packet_id - visit.entered_packet_id) * 1001 / 60)
        extra = {"lane_ms": lane_ms, "entered_packet_id": visit.entered_packet_id,
                 "rejoined_packet_id": visit.packet_id, "seen_by": visit.seen_by}
        if self._line is not None and visit.entered_index is not None and visit.index is not None:
            # the same stretch of track on the racing line's own lap
            racing = self._line.packets_between(visit.entered_index, visit.index)
            extra["lane_loss_ms"] = lane_ms - round(racing * 1001 / 60)
        run, current = lap_in_progress(self.store, self.session_id)
        serviced = [s for s in self.store.pit_stops(self.session_id)
                    if s.source == tyre_rules.TELEMETRY and s.run == run and s.detail
                    and visit.entered_packet_id <= s.detail.get("packet_id", -1) <= visit.packet_id]
        if serviced:
            self.store.add_pit_stop_detail(serviced[-1].id, extra, elapsed_ms)
        elif visit.seen_by == "position" and not visit.crossed_line:
            # slow and well off the line, but no service and no finish line: run-off, not pits
            if self._sectors is not None:
                self._sectors.relabel("pit", "off")
            self._notify(f"off the track for {lane_ms / 1000:.1f} s: not counted as a pit stop")
            return
        else:
            first_lap = tyre_rules.lap_for_new_tyres(current, self.lap_fraction())
            if not any(s.source == tyre_rules.TELEMETRY and (s.run, s.lap_number) == (run, first_lap)
                       for s in self.store.pit_stops(self.session_id)):
                self.store.add_pit_stop(
                    self.session_id, lane_ms, tyre_rules.TELEMETRY,
                    started_elapsed_ms=max(0, elapsed_ms - lane_ms), lap_number=first_lap, run=run,
                    detail={"fuel_added": 0.0, "fuel_seconds": 0.0, "tyres_changed": False,
                            "no_service": True, **extra})
        self._notify(f"back on track: {lane_ms / 1000:.1f} s from leaving it to rejoining")

    def _record_stop(self, service: PitService, elapsed_ms: int) -> None:
        """store a pit stop seen in telemetry, against the first lap after it."""
        run, current = lap_in_progress(self.store, self.session_id)
        first_lap = tyre_rules.lap_for_new_tyres(current, self.lap_fraction())
        stopped_ms = round(service.stationary_packets * 1001 / 60)
        if any(s.source == tyre_rules.TELEMETRY and (s.run, s.lap_number) == (run, first_lap)
               for s in self.store.pit_stops(self.session_id)):
            return
        detail = {"fuel_added": round(service.fuel_added, 2),
                  "fuel_seconds": round(service.fuel_packets * 1001 / 60000, 2),
                  "tyres_changed": service.tyres_changed,
                  "lap_count": service.lap_count,
                  "started_packet_id": service.started_packet_id,
                  "packet_id": service.packet_id}
        if service.partly_seen:
            detail["partly_seen"] = True
            if not service.tyres_changed:
                # not seen to change is not the same as kept
                detail["tyres_changed"] = None
        self.store.add_pit_stop(
            self.session_id, stopped_ms, tyre_rules.TELEMETRY,
            started_elapsed_ms=max(0, elapsed_ms - stopped_ms), lap_number=first_lap, run=run,
            detail=detail)
        if service.tyres_changed:
            self._align_tyres(run, first_lap, elapsed_ms)
            self._assume_tyres(run, first_lap, elapsed_ms)
        if service.partly_seen:
            self._notify(f"pit stop, not all of it seen: at least {service.fuel_added:.1f} l "
                         f"of fuel went in" + (" and new tyres" if service.tyres_changed else ""))
            return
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

    def _assume_tyres(self, run: int, first_lap: int, elapsed_ms: int) -> None:
        """tyres are on from this lap and nobody has said which: enter what the race's
        rules make of it, marked as taken and not entered.

        at the start that is only ever the one compound the race allows. at a stop
        it may be a guess, which the driver is then asked about.
        """
        sets = [s for s in self.store.tyre_sets(self.session_id) if s.run == run]
        if any(s.from_lap >= first_lap for s in sets):
            return
        before = tyre_rules.fitted(sets, run, first_lap - 1)
        taken = tyre_rules.assumed(self.settings.usable_tyres,
                                   None if before is None else before.compound)
        if taken is None or (first_lap == 1 and taken[1] != tyre_rules.ONLY):
            return
        compound, why = taken
        self.store.set_tyres(self.session_id, run, first_lap, compound, elapsed_ms, assumed=why)
        name = tyre_rules.COMPOUNDS.get(compound, compound)
        self._notify({
            tyre_rules.ONLY: f"tyres: {name}, the only compound this race allows",
            tyre_rules.OTHER: f"new tyres taken to be {name}, the other of the two this race "
                              f"allows; tap the tyres if not",
            tyre_rules.SAME: f"new tyres taken to be {name} again until you say",
        }[why])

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

    def _note_motion(self, sample: TelemetrySample) -> None:
        """how long the car last stood still, and how far it has gone since."""
        packet = sample.packet
        if packet.loading:
            # the game puts the car on the road: a grid, a pit box, or rolling up to a start
            self._arrived = self._just_put_down = True
            self._stood = self._last_stood = 0
            self._moved_m = 0.0
            self.on_grid = False
        elif self._just_put_down:
            self._just_put_down = False
            self.on_grid = packet.lap_count == 0 and self._on_the_road_driven(packet.position)
        if packet.lap_count != 0:
            self.on_grid = False
        if packet.lap_count == 0:
            self._clock_at_0 = packet.lap_clock_ms is not None
        elif packet.lap_count != 1:
            self._clock_at_0 = False
        if sample.packet.speed_mps < 0.5:
            self._stood += 1 + sample.missed_before
            self._moved_m = 0.0
            return
        if self._stood:
            self._last_stood, self._stood = self._stood, 0
        self._moved_m += sample.packet.speed_mps * TICK_S * (1 + sample.missed_before)

    def _on_the_road_driven(self, position) -> bool:
        """whether a place is on the road the laps here were driven on, not beside it."""
        road = self._line or self._road_driven
        if road is None:
            return False
        x, y, z = position
        away, index = road.locate(x, z)
        level = index >= len(road.heights) or abs(y - road.heights[index]) <= GRID_HEIGHT_M
        return away <= GRID_FROM_ROAD_M and level

    def knows_the_road_of(self, other: "SessionTracker") -> None:
        """the room is the same one: a grid here is on the road the other's laps were on."""
        self._road_driven = other._line or other._road_driven

    @property
    def left_the_race(self) -> bool:
        """the race is running and the game has taken the car off the road: called off,
        restarted, or quit. nothing in telemetry says which."""
        if self._off_road_ns is None:
            return False
        since, latest = self._off_road_ns
        return self.clock.status == RUNNING and self.racing \
            and latest - since >= LEFT_THE_RACE_NS

    def _start_kind(self, packet=None) -> str:
        """how the lap that begins on this packet began: on a grid, out of the pits, or moving."""
        # still standing counts as having stood: nothing says the counter waits for the car
        stood = self._stood or self._last_stood
        if stood >= GRID_STOOD_PACKETS and self._moved_m <= GRID_MOVED_M:
            return STANDING
        if stood and self._moved_m > GRID_MOVED_M and packet is not None \
                and packet.has_lap_clock and not self._clock_at_0:
            return FROM_PITS
        return ROLLING

    def before_the_line_ms(self, packet) -> int | None:
        """how long the game's clock for lap 1 had run when lap 1 began on this packet.

        a rolling start in a lobby: the cars are driven up to the line, the
        race and its clock begin, and the lap counter goes to 1 only at the
        line, seconds later. None when lap 1 and its clock began together.
        """
        return packet.lap_clock_ms if self._clock_at_0 else None

    def _race_begins(self, packet, kind: str | None) -> bool:
        """whether the lap 1 that begins on this packet is a race's, by what the game shows.

        a car on the move from the first is no sign of one in a session the driver has said
        is not a race.

        a race of a set number of laps says so itself. so does a start from a
        grid, a lap clock already running at the line, and a car that has been
        moving ever since the game put it on the road: a car leaving the pits
        stood in them first, in every one recorded.
        """
        return packet.total_laps > 0 or kind == STANDING \
            or self.before_the_line_ms(packet) is not None \
            or (kind == ROLLING and self._arrived and not self._stood and not self._last_stood
                and not (self.warm_up and self._said_by_the_driver()))

    def _is_race(self, packet, kind: str | None) -> bool:
        """whether laps that begin now are a race, in a session set up for one.

        where the game does not show it, a length given by the driver means a
        race: a timed one cannot be followed without. that holds unless the car
        was seen to leave the pits, or the session follows a race by itself.
        """
        if self._race_begins(packet, kind):
            return True
        given = self.config.duration_ms is not None or self.config.race_laps is not None
        return given and self._length_means_race and kind != FROM_PITS

    def _said_by_the_driver(self) -> bool:
        taken = self.store.last_event(self.session_id, "taken_as")
        return taken is not None and taken.payload.get("why") == BY_THE_DRIVER

    def _take_as(self, what: str, why: str) -> None:
        self.warm_up = what == "warm_up"
        self.store.log_event(self.session_id, "taken_as", {"what": what, "why": why},
                             self.clock.real_elapsed_ms())

    def _race_after_all(self) -> None:
        """a start that was withdrawn had been a warm-up's: the one that counts is a race's."""
        taken = self.store.last_event(self.session_id, "taken_as")
        if taken is not None and taken.payload.get("what") == "warm_up":
            self._take_as("race", "started again, as a race")

    def take_as_race(self) -> None:
        """the driver says these laps are the race after all."""
        if not self.warm_up:
            return
        self._take_as("race", BY_THE_DRIVER)
        if self.joined_on_lap is not None and self.laps.state.run == 1 \
                and self.store.last_event(self.session_id, "clock_estimated") is None:
            # joined with nothing to say it was a race: its clock began long before
            self._estimate_clock(self.store.last_event(self.session_id, "session_started").payload)

    def take_as_laps(self) -> None:
        """the driver says there is no race on: a time trial, say, which the game also begins
        with the car already moving."""
        if self.config.mode != RACE or self.clock.status != RUNNING:
            raise ValueError("there is no race being followed")
        if self.config.race_laps is not None:
            raise ValueError("the game gives this a distance in laps, so it is a race")
        if not self.warm_up:
            self._take_as("warm_up", BY_THE_DRIVER)

    @property
    def racing(self) -> bool:
        """whether this is a race, or a session waiting for one."""
        return self.config.mode == RACE and not self.warm_up

    # what the driver calls laps with no race on

    @property
    def named(self) -> str | None:
        """practice or qualifying, where the driver said so; it settles what is shown, and
        nothing about what is recorded."""
        said = self.store.last_event(self.session_id, "named")
        return None if said is None else said.payload.get("as")

    def start_kind_now(self, packet) -> str:
        """how a lap 1 beginning on this packet would have begun."""
        return self._start_kind(packet)

    def start_seen(self) -> dict:
        """what this session saw of the car before lap 1, for the session that takes the start."""
        return {"stood": self._stood, "last_stood": self._last_stood, "moved_m": self._moved_m,
                "arrived": self._arrived, "clock_at_0": self._clock_at_0,
                "on_grid": self.on_grid}

    def take_over(self, seen: dict) -> None:
        """what the car has done before lap 1, from the session that was watching it."""
        self._stood, self._last_stood = seen["stood"], seen["last_stood"]
        self._moved_m, self._arrived = seen["moved_m"], seen["arrived"]
        self._clock_at_0 = seen["clock_at_0"]
        self.on_grid = seen["on_grid"]
        self._armed_watching = True

    def expect_start(self, seen: dict) -> None:
        """the next packet is lap 1 beginning, seen by the session this one takes over from."""
        self.take_over(seen)
        self._armed_lap_count = 0

    def _off_the_road(self) -> None:
        """the packets have stopped being about the driver's car on the road."""
        if not self._on_road:
            return
        self._on_road = False
        self._stood = self._last_stood = 0
        self._moved_m = 0.0
        self._arrived = self._clock_at_0 = False
        self.on_grid = self._just_put_down = False
        self._armed_watching = False
        self._armed_steady = 0
        if self.clock.status != RUNNING:
            return
        self.laps.unseen()
        self._off_road = OffRoad()
        self._tyres.reset()
        self._progress.lost()
        self._recorder.lost()
        self._behind_ticks = None
        if self._live is not None:
            self._live.lost()
        self._trace = None
        if self._sectors is not None:
            self._sectors.lap_started(None)

    def _watch_for_start(self, sample: TelemetrySample) -> bool:
        """start the clock when this packet calls for it.

        true when the session joined one already under way, in which case this
        same packet is then taken in like any other: it may end a lap.
        """
        packet = sample.packet
        lap_count = packet.lap_count
        if lap_count < 0:
            return False
        previous, self._armed_lap_count = self._armed_lap_count, lap_count
        observed, self._armed_watching = self._armed_watching, True
        self._armed_steady = self._armed_steady + 1 if observed and lap_count == previous else 0
        if previous == 0 and lap_count == 1:
            self.start_kind = self._start_kind(packet) if observed else None
            before_ms = self.before_the_line_ms(packet) if observed else None
            if self.config.mode == RACE and not self._is_race(packet, self.start_kind):
                self._take_as("warm_up", "lap 1 began out of the pits, with no race clock "
                                         "running" if self.start_kind == FROM_PITS else
                                         "lap 1 began with the car moving, and no race "
                                         "distance from the game or the driver")
                self._notify("laps with no race on: recorded as laps. a race is followed by "
                             "itself when its grid forms")
            else:
                self._race_after_all()
            # the session's clock is the race's: where the game began timing before the line,
            # it began then
            self.clock.start(at_ns=sample.received_ns - (before_ms or 0) * 1_000_000)
            self.laps = LapTracker.started_at(sample)
            self._off_road = OffRoad(whole=True)
            self._off_road.feed(packet.surfaces)
            self._tyres.reset()
            self._tyres.add(sample.packet.tyre_temps)
            self._progress.lap_started()
            self._recorder.lap_started(sample.packet.packet_id)
            self._recorder.add(sample.packet)
            self._trace, self._trace_start = [], sample.packet.packet_id
            self._last_received_ns = sample.received_ns
            self._started(START_ON_LAP_COUNTER, sample.packet.packet_id, observed, {
                **({"start": self.start_kind} if self.start_kind else {}),
                **({"before_the_line_ms": before_ms} if before_ms else {})})
            self._choose_reference()
            return False
        if lap_count >= 1 and not packet.loading and self.joins_under_way:
            # past the start already. a lap seen to begin is where any session joins: the lap
            # that ended there has the game's own time. practice and qualifying, with no race
            # clock to line up, also join partway round a lap
            lap_began = observed and previous is not None and previous >= 1 \
                and lap_count == previous + 1 and sample.missed_before == 0
            steady = self.config.mode != RACE and not packet.paused \
                and self._armed_steady >= JOIN_STEADY_PACKETS
            if lap_began or steady:
                self._join(sample, previous if lap_began else lap_count)
                return True
        if lap_count != previous:
            self.store.save_tracker(self.session_id, TrackerState(lap_count=lap_count))
        return False

    def _join(self, sample: TelemetrySample, on_lap: int) -> None:
        """start the clock with the game already on a lap whose start was not seen."""
        packet = sample.packet
        self.clock.start(at_ns=sample.received_ns)
        self.laps = LapTracker.under_way(on_lap)
        self._tyres.reset()
        self._progress.lost()
        self._recorder.lost()
        self._trace = None
        self._last_received_ns = sample.received_ns
        self.joined_on_lap = on_lap
        before = {"laps_before": packet.lap_count - 1, "last_lap_ms": packet.last_lap_ms}
        self._started(START_UNDER_WAY, packet.packet_id, True, {"lap_count": on_lap, **before})
        if self.config.mode == RACE and not self._is_race(packet, None):
            self._take_as("warm_up", "joined laps with no race distance from the game or "
                                     "the driver")
        else:
            self._race_after_all()
        if self.config.mode != RACE or self.warm_up:
            self._notify(f"joined on lap {on_lap}: recording from here")
            return
        self._estimate_clock(before)
        self._notify(f"joined the race as lap {packet.lap_count} began. the session clock is an "
                     f"estimate from the last lap: line it up with the game's if it matters")

    def _estimate_clock(self, joined: dict) -> None:
        """a race joined under way has been running for as long as the laps before took. only
        the last of them is known, so the others are taken to have been as long."""
        laps_before, lap_ms = joined.get("laps_before") or 0, joined.get("last_lap_ms")
        if not lap_ms or laps_before < 1:
            return
        estimate = laps_before * lap_ms
        self.clock.adjust(estimate)
        self.store.save_clock(self.session_id, self.clock.state, "clock_estimated",
                              self.clock.real_elapsed_ms(), {
                                  "laps_before": laps_before, "lap_ms": lap_ms,
                                  "adjust_ms": estimate})

    def _carry_tyres(self, from_run: int, to_run: int, elapsed_ms: int) -> None:
        """laps with no race on: a new run starts on the compound the last one ended on.

        it is what the driver most often did, and one tap puts it right when not.
        """
        if self.racing:
            return
        sets = self.store.tyre_sets(self.session_id)
        earlier = [s for s in sets if s.run == from_run]
        if not earlier or any(s.run == to_run for s in sets):
            return
        compound = max(earlier, key=lambda s: s.from_lap).compound
        self.store.set_tyres(self.session_id, to_run, 1, compound, elapsed_ms)
        self._notify(f"new run: taken to be on {tyre_rules.COMPOUNDS.get(compound, compound)} "
                     f"again; tap the tyres if they were changed")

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
        if code > 0 and sample.packet.fuel_capacity != self._fuel_capacity:
            self._fuel_capacity = sample.packet.fuel_capacity
            self.store.set_fuel_capacity(self.session_id, self._fuel_capacity)

        if self._track_detector is None:
            return
        detector = self._track_detector
        checks = detector.checks
        match = detector.process(sample)
        if match is None:
            if self._track_carried_from is not None and detector.checks > checks \
                    and self.track_id in detector.known \
                    and self.track_id not in detector.plausible:
                # a lap has been driven and it is not a lap of the track carried here
                self._drop_track({"was": self.track_id, "why": "the first lap does not fit it",
                                  "carried_from": self._track_carried_from}, elapsed_ms)
            return
        evidence = {"overlap": round(match.overlap, 4),
                    "runner_up_overlap": None if match.runner_up_overlap is None
                    else round(match.runner_up_overlap, 4)}
        if match.track_id == self.track_id:
            self.store.log_event(self.session_id, "track_confirmed", {
                "track_id": match.track_id, **evidence}, elapsed_ms)
            self._track_detector = self._track_carried_from = None
            return
        if self.track_id is not None:
            evidence["was"] = self.track_id
        self._set_track(match.track_id, evidence, elapsed_ms)

    def _set_track(self, track_id: int, evidence: dict, elapsed_ms: int | None) -> None:
        track = catalog.tracks().get(track_id)
        self.track_id = track_id
        self._track_detector = self._track_carried_from = None
        self.store.set_track(self.session_id, track_id, track.name if track else None, evidence,
                             elapsed_ms)
        self.config = self.store.session(self.session_id).config
        if self.clock.status == RUNNING:
            self._choose_reference()
        self._notify(f"track: {track.name if track else f'unknown (id {track_id})'}")
        if evidence.get("by") not in (CARRIED, ROAD_SO_FAR):
            self._name_the_same_road(elapsed_ms)

    def _drop_track(self, payload: dict, elapsed_ms: int | None) -> None:
        self.track_id = self._track_carried_from = None
        self.store.drop_track(self.session_id, payload, elapsed_ms)
        self.config = self.store.session(self.session_id).config
        self._choose_reference()
        self._notify("track: not the one the laps before were on. it will be named from the "
                     "laps driven here")

    def _read_the_road(self, elapsed_ms: int | None) -> None:
        """the racing line just set, read against the roads driven before under a name.

        it names a track nothing else could: one with no outline and no sector
        map, once it has been picked by hand on any earlier day. and it bears
        out a track carried from the session before, or drops it, where the
        track has no outline to do that with.
        """
        carried = self._track_carried_from
        if self.track_id is not None and carried is None:
            self._name_the_same_road(elapsed_ms)
            return
        roads = self.store.roads(self.session_id)
        on = [(track_id, session_id) for track_id, session_id, points, _ in roads
              if one_road(self._line.points, points)]
        if carried is not None:
            here = [session_id for track_id, session_id in on if track_id == self.track_id]
            if here:
                self.store.log_event(self.session_id, "track_confirmed", {
                    "track_id": self.track_id, "by": "road", "from_session": here[0]}, elapsed_ms)
                self._track_detector = self._track_carried_from = None
                self._name_the_same_road(elapsed_ms)
                return
            if not any(track_id == self.track_id for track_id, *_ in roads):
                # no lap kept there to set this one beside: it stands as carried
                return
            self._drop_track({"was": self.track_id, "why": "the laps here are on another road",
                              "carried_from": carried}, elapsed_ms)
        if len({track_id for track_id, _ in on}) == 1:
            self._set_track(on[0][0], {"by": "road", "from_session": on[0][1]}, elapsed_ms)

    def _read_a_lap_of_the_road(self, path: list, elapsed_ms: int | None) -> None:
        """a lap that gave no racing line, as a first lap from a grid does not, set beside
        the road of a track carried here that has no outline: most of a lap is enough to
        say whether it is that track's."""
        carried = self._track_carried_from
        if carried is None or len(path) < 2 or (
                self._track_detector is not None and self.track_id in self._track_detector.known):
            return
        roads = [(session_id, points) for track_id, session_id, points, _
                 in self.store.roads(self.session_id) if track_id == self.track_id]
        if not roads:
            return
        lap = path[::STEP]
        for session_id, points in roads:
            if most_of_a_lap_of(lap, points):
                self.store.log_event(self.session_id, "track_confirmed", {
                    "track_id": self.track_id, "by": "road", "from_session": session_id},
                    elapsed_ms)
                self._track_detector = self._track_carried_from = None
                return
        self._drop_track({"was": self.track_id, "why": "the laps here are on another road",
                          "carried_from": carried}, elapsed_ms)

    def _name_the_same_road(self, elapsed_ms: int | None) -> None:
        """earlier sessions on this road that never got a track are at this one."""
        if self._line is None or self.track_id is None or self._track_carried_from is not None:
            return
        track = catalog.tracks().get(self.track_id)
        for session_id, points in self.store.unnamed_roads(self.session_id):
            if one_road(self._line.points, points):
                self.store.set_track(session_id, self.track_id, track.name if track else None,
                                     {"by": "road", "from_session": self.session_id})

    @property
    def track_candidates(self) -> tuple[int, ...]:
        """layouts that fit what was driven equally well, when no one of them could be picked."""
        return () if self._track_detector is None else self._track_detector.candidates

    def carry_track(self, track_id: int, from_session: int) -> None:
        """the track of the session this one follows on the same console, to go by until
        the first lap here has been driven: that lap confirms it, names another, or drops it."""
        if track_id in catalog.tracks():
            self._set_track(track_id, {"by": CARRIED, "from_session": from_session}, None)
            self._track_detector, self._track_carried_from = TrackDetector(), from_session

    def follow(self, session_id: int, why: str) -> None:
        """this session takes over from another on the same console."""
        self.store.log_event(self.session_id, "follows", {"session": session_id, "why": why})
        self._read_what_it_follows()

    def _read_what_it_follows(self) -> None:
        follows = self.store.last_event(self.session_id, "follows")
        why = None if follows is None else follows.payload.get("why")
        # a race that takes over from practice or qualifying waits for its own start: the
        # car may still be out on the session before
        self.joins_under_way = why not in (PRACTICE, QUALIFYING)
        # a length the driver gave was given for a race. in a session that follows a race
        # by itself it is still how long the next race is, but not a reason to take
        # whatever laps come next for that race
        self._length_means_race = why not in AFTER_A_RACE

    def set_race_length(self, laps: int | None = None, duration_ms: int | None = None,
                        as_race: bool = True) -> None:
        """the driver says how long the race is, with the session already under way. a
        warm-up given a length is the race, unless the length is for the race still to come
        (as_race false): then it is kept for that race and the warm-up stays one."""
        if self.config.mode != RACE:
            raise ValueError("only a race has a length")
        if self.clock.status == ENDED:
            raise ValueError("this session has ended")
        if (laps is None) == (duration_ms is None):
            raise ValueError("give the race's laps or its minutes, one of them")
        elapsed = self.clock.real_elapsed_ms()
        if laps is not None:
            self.store.set_race_laps(self.session_id, laps, {"by": "driver"}, elapsed)
        else:
            self.store.set_duration(self.session_id, duration_ms, {"by": "driver"}, elapsed)
            self.clock.set_duration(duration_ms)
        self.config = self.store.session(self.session_id).config
        if as_race:
            self.take_as_race()

    def set_expected(self, lap_ms: int | None, fuel_per_lap: float | None, payload: dict) -> None:
        """the lap time and fuel a lap to go by until this session has measured its own."""
        self.store.set_expected(self.session_id, lap_ms, fuel_per_lap, payload,
                                self.clock.real_elapsed_ms())
        self.config = self.store.session(self.session_id).config

    def choose_track(self, track_id: int) -> None:
        """the driver says which layout this is, when telemetry could not tell."""
        if track_id not in catalog.tracks():
            raise ValueError(f"no track with id {track_id}")
        self._set_track(track_id, {"chosen_by": "driver"}, self.clock.real_elapsed_ms())

    def _began_before_the_line(self, lap: LapEvent, elapsed_ms: int) -> bool:
        """a race's lap 1 that took longer, by the game, than there has been since the lap
        counter moved: the game began timing before the line, and the race began then.

        the packet with a lap clock shows that as it happens. this is for the
        short packet, where the first sign of it is lap 1's own time. true when
        the session clock was put back.
        """
        if self.config.mode != RACE or self.warm_up or self._has_lap_clock \
                or (lap.run, lap.lap_number) != (1, 1) or not lap.ticks \
                or lap.duration_ms is None or self.joined_on_lap is not None:
            return False
        started = self.store.last_event(self.session_id, "session_started")
        if started is None or started.payload.get("trigger") != START_ON_LAP_COUNTER \
                or not started.payload.get("transition_observed") \
                or started.payload.get("before_the_line_ms"):
            return False
        per_tick = Fraction(1000 if self.clock_mode == clockrate.GAME else 1001, 60)
        early = round(lap.duration_ms - lap.ticks * per_tick)
        if not EARLY_START_MS[0] <= early <= EARLY_START_MS[1]:
            return False
        self.clock.began_earlier(early)
        if self.clock_mode is None:
            self._early_lap_ticks = lap.ticks
        self.store.save_clock(self.session_id, self.clock.state, "clock_put_back", elapsed_ms, {
            "before_the_line_ms": early, "by": "lap 1's time", "lap_ms": lap.duration_ms,
            "ticks": lap.ticks})
        self._notify(f"the game began timing this race {early / 1000:.1f} s before the lap "
                     f"counter moved: the session clock now starts there too")
        return True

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
            if mode == clockrate.GAME and self._early_lap_ticks:
                # lap 1 was measured in real time before the clock was known to be the game's
                self.clock.began_earlier(round(Fraction(self._early_lap_ticks, 60)))
                self.store.save_clock(self.session_id, self.clock.state, "clock_put_back",
                                      elapsed_ms, {"by": "the game's clock rate"})
            self._early_lap_ticks = None
            self._notify({
                clockrate.GAME: "clock: this race runs on the game's clock, 0.1% slower than real "
                                "time; the session clock now follows it",
                clockrate.REAL: "clock: this session's timing follows real time",
                clockrate.CONFLICT: "clock: lap times disagree about the game's clock; "
                                    "using real time",
            }[mode])

    def _slept_ms(self, sample: TelemetrySample) -> int:
        """time the computer was asleep before this packet, with the clock moved on by it.

        the monotonic clock stops during sleep, so afterwards the session clock
        is behind. two things that do not stop say by how much: the wall clock,
        and the game, whose packet ids kept counting. the clock is moved on
        only when both say so, by the lesser of the two.
        """
        if sample.missed_before < GAP_EVENT_PACKETS or sample.stream_restarted:
            return 0
        ahead_ms = self.clock.drift_ms() or 0
        game_ms = sample.missed_before * 1001 // 60
        if ahead_ms < ASLEEP_MS or game_ms < ASLEEP_MS:
            return 0
        slept_ms = min(ahead_ms, game_ms)
        self.clock.catch_up(slept_ms)
        return slept_ms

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
        pool = counted
        if on_now is not None and mode == pace_calc.ROLLING:
            same = [l for l in counted
                    if (f := tyre_rules.fitted(sets, l.run, l.lap_number)) is not None
                    and f.compound == on_now.compound]
            on_tyres = pace_calc.summarise(same, self.config.rolling_window)
            if on_tyres.eligible_laps:
                chosen_from, on_compound, pool = on_tyres, True, same
        # and laps on a track as it is now, dry or wet, more than laps on it as it was
        said = [e for e in self.store.conditions(self.session_id) if e.kind == "track"]
        surface_now = self.conditions_now().get(SURFACE) if said else None
        on_surface = False
        if said and mode == pace_calc.ROLLING:
            alike = [l for l in pool
                     if self.conditions_at(l.run, l.lap_number, said).get(SURFACE) == surface_now]
            if len(alike) < len(pool):
                as_now = pace_calc.summarise(alike, self.config.rolling_window)
                if as_now.eligible_laps:
                    chosen_from, on_surface = as_now, True
            else:
                on_surface = bool(chosen_from.eligible_laps)
        choice = pace_calc.choose(chosen_from, mode, self.config.expected_lap_ms, manual_pace_ms)
        # a warm-up counts nothing down, whatever length the race it precedes was given
        remaining = None if self.warm_up else self.clock.remaining_ms()
        current = None
        if packet_id is not None and self.clock.status == RUNNING:
            ticks = self.laps.current_lap_ticks(packet_id)
            if self._lap_clock[0] == packet_id and self._lap_clock[1] is not None \
                    and self.laps.lap_count:
                # the longest packet carries the game's own clock for the lap. it is right
                # where counting packets is not: a lap whose start was not seen, and lap 1
                # of a race the game began timing before the line
                current = self._lap_clock[1]
            elif ticks is not None:
                # the game times a lap on the same clock as the session
                current = int(ticks * Fraction(1001, 60) * self.clock.rate)

        # a race of a set number of laps is over when that many are done; a timed race once a
        # lap has been completed after the time ran out
        race_laps = None if self.warm_up else self.config.race_laps
        duration = None if self.warm_up else self.config.duration_ms
        # the lap counter is not known until a packet has come
        laps_done = max((self.laps.lap_count or 1) - 1, 0)
        if race_laps is not None:
            finished = laps_done >= race_laps
        else:
            finished = duration is not None and any(
                l.completed_elapsed_ms is not None
                and self.clock.scale(l.completed_elapsed_ms) >= duration for l in stored)

        prediction = fewest = most = None
        pits, stops_included, refuel_ms = (), 0, 0
        loss, refuel_lps, _ = self.stop_model()
        timed = race_laps is None and remaining is not None and choice.pace_ms is not None
        if not finished and (race_laps is not None or timed):
            pits = self.config.planned_pit_losses_ms[len(stops):]
            state = RaceState(remaining, len(stored), current or 0) if timed else None

            def project(losses) -> Prediction:
                if race_laps is not None:
                    return predict_laps(laps_done, race_laps, choice.pace_ms, current, losses)
                return predict(state, choice.pace_ms, losses)

            if current is not None or race_laps is not None:
                prediction = project(pits)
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
                            prediction = project(pits)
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
                if timed:
                    slow, fast = choice.pace_ms, choice.pace_ms
                    if choice.source == pace_calc.ROLLING:
                        slow, fast = chosen_from.rolling_slowest_ms, chosen_from.rolling_fastest_ms
                    fewest, most = pace_range(state, fast, slow, pits)
            else:
                # lap progress unknown: it has either just begun or is about to end
                fewest = predict(RaceState(remaining, len(stored), 0), choice.pace_ms, pits)
                most = predict(RaceState(remaining, len(stored), int(choice.pace_ms)),
                               choice.pace_ms, pits)

        to_flag = None
        if race_laps is not None and prediction is not None \
                and prediction.time_to_last_lap_ms is not None:
            to_flag = round(prediction.time_to_last_lap_ms)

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
            surface=surface_now,
            pace_on_surface=on_surface,
            pits=tuple(pits),
            stops_included=stops_included,
            stop_loss_ms=loss,
            refuel_ms=refuel_ms if stops_included else 0,
            race_laps=race_laps,
            time_to_flag_ms=to_flag,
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
        earlier = self.settings
        before = earlier.as_dict()
        self.store.set_race_settings(self.session_id, settings.as_dict(),
                                     self.clock.real_elapsed_ms())
        lobby = {key: getattr(settings, key) for key in LOBBY_CONDITIONS
                 if getattr(settings, key) is not None}
        if lobby and any(before.get(key) != lobby.get(key) for key in LOBBY_CONDITIONS):
            # the wear or fuel rate was changed: laps from here are driven under the new one
            self.store.set_conditions(self.session_id, *self._applies_from(), "lobby", lobby,
                                      self.clock.real_elapsed_ms())
        was, now = self.weather_now(earlier), self.weather_now(settings)
        if now is not None and (was is None
                                or weather_rules.surface(now) != weather_rules.surface(was)):
            # the weather entered makes the track dry or wet from here on
            self._track_is(weather_rules.surface(now))
        self._block_surface = None
        return settings

    # the weather and the track

    def weather_now(self, settings: RaceSettings | None = None,
                    elapsed_ms: int | None = None) -> str | None:
        """the weather value in force as it was entered: the preset, or the block of custom
        weather the race clock is in. before a race has started that is the first block,
        and so it is for laps with no race on. None when no weather was entered."""
        settings = self.settings if settings is None else settings
        if settings.weather:
            return settings.weather
        if not settings.weather_blocks:
            return None
        if elapsed_ms is None:
            elapsed_ms = self.clock.elapsed_ms() if self.clock.status == RUNNING else 0
        at = elapsed_ms if self.racing else 0
        return settings.weather_blocks[weather_rules.block_at(settings.weather_blocks, at or 0)]

    def _track_is(self, surface: str) -> None:
        if self.conditions_now().get(SURFACE) != surface:
            self.store.set_conditions(self.session_id, *self._applies_from(), "track",
                                      {SURFACE: surface}, self.clock.real_elapsed_ms())
            self._choose_reference()

    def set_surface(self, surface: str) -> None:
        """the driver says the track is dry or wet from here on. it stands until the weather
        entered next goes from dry to rain or back."""
        if surface not in weather_rules.SURFACES:
            raise ValueError(f"the track is one of {', '.join(weather_rules.SURFACES)}")
        self._track_is(surface)

    def _weather_moves_on(self, laps: list[LapEvent], elapsed_ms: int) -> None:
        """a lap has begun in a race with custom weather: when the block it begins in makes
        the track other than the block the lap before began in did, the track is that from
        this lap. what the driver said meanwhile stands until then."""
        blocks = self.settings.weather_blocks
        if not blocks or not self.racing:
            return
        at = self.clock.scale(elapsed_ms)
        now = weather_rules.surface(blocks[weather_rules.block_at(blocks, at)])
        was = self._block_surface
        if was is None:
            # not followed from the start, as after the app was closed: by where the lap
            # just ended began
            lasted = sum(lap.duration_ms or 0 for lap in laps)
            was = weather_rules.surface(blocks[weather_rules.block_at(blocks, at - lasted)])
        self._block_surface = now
        if now != was:
            self._track_is(now)

    # what a run is driven under

    def _applies_from(self) -> tuple[int, int]:
        """the run and lap that something set now counts from: the next run when the car
        is in the pits between runs, the lap in progress otherwise."""
        if self.between_runs():
            return self.laps.state.run + 1, 1
        return lap_in_progress(self.store, self.session_id)

    def set_car_setup(self, entered: dict) -> dict:
        """the car's own settings, as the driver has them from here on."""
        setup = parse_setup(entered)
        self.store.set_conditions(self.session_id, *self._applies_from(), "car", setup,
                                  self.clock.real_elapsed_ms())
        return setup

    def conditions_at(self, run: int, lap: int, entries=None) -> dict:
        """the lobby's rates, the track's surface and the car's settings in force on a lap.
        they carry from run to run until changed."""
        entries = self.store.conditions(self.session_id) if entries is None else entries
        merged = {}
        for kind in ("lobby", "track", "car"):
            earlier = [e for e in entries if e.kind == kind and (e.run, e.from_lap) <= (run, lap)]
            if earlier:
                merged.update(max(earlier, key=lambda e: (e.run, e.from_lap)).settings)
        return merged

    def conditions_now(self) -> dict:
        return self.conditions_at(*self._applies_from())

    def stop_model(self) -> tuple[Fraction | None, float | None, bool]:
        """what a stop costs before refuelling, the refuelling rate, and whether the cost is measured.

        a stop seen in telemetry gives the time its refuelling took, which is
        taken off its cost to leave the part every stop has. a stop known only
        from a tyre entry cannot be split, so its whole cost is used. a stop that
        was only partly seen measures neither and is left out. until a stop has
        been measured, the figures entered as race settings stand in.
        """
        seen = {(s.run, s.lap_number): s.detail or {}
                for s in self.store.pit_stops(self.session_id)
                if s.source == tyre_rules.TELEMETRY}
        bases, rates = [], []
        for stop, loss in self.stop_losses().items():
            detail = seen.get(stop, {})
            if detail.get("partly_seen"):
                # a least figure for the fuel and no time for it: no measure of either
                continue
            fuel_seconds = detail.get("fuel_seconds") or 0
            if detail.get("fuel_added") and fuel_seconds:
                rates.append(detail["fuel_added"] / fuel_seconds)
            if loss is not None and loss - round(fuel_seconds * 1000) > 0:
                bases.append(loss - round(fuel_seconds * 1000))
        settings = self.settings
        base = sum(bases) / len(bases) if bases else settings.stop_loss_ms
        rate = sum(rates) / len(rates) if rates else settings.refuel_lps
        return base, rate, bool(bases)

    def stints(self) -> list[Stint]:
        """each set of tyres in turn, with its stint delta. a new stint starts where tyres change.

        with no tyres entered, a stint runs from the start or from a stop at
        which telemetry saw the tyres change.
        """
        laps = self.store.laps(self.session_id)
        sets = self.store.tyre_sets(self.session_id)
        stops = self.store.pit_stops(self.session_id)
        run, current = lap_in_progress(self.store, self.session_id)
        spoiled = tyre_rules.spoiled_laps(sets, stops)
        sector_count = self._line.sectors if self._line is not None else 0

        starts = {(s.run, s.from_lap): s for s in sets}
        for stop in stops:
            if stop.source == tyre_rules.TELEMETRY and stop.detail \
                    and stop.detail.get("tyres_changed") and stop.run is not None:
                starts.setdefault((stop.run, stop.lap_number), None)
        for lap_run in {lap.run for lap in laps} | {run}:
            starts.setdefault((lap_run, 1), None)
        ordered = sorted(starts)

        out = []
        for position, (stint_run, from_lap) in enumerate(ordered):
            later = [lap for r, lap in ordered[position + 1:] if r == stint_run]
            until = later[0] if later else None
            mine = [lap for lap in laps if lap.run == stint_run and lap.lap_number >= from_lap
                    and (until is None or lap.lap_number < until)]
            tyre_set = tyre_rules.fitted(sets, stint_run, from_lap)
            out.append(Stint(
                stint_run, from_lap, None if tyre_set is None else tyre_set.compound,
                None if tyre_set is None else tyre_set.id,
                stint_run == run and from_lap <= current and (until is None or current < until),
                stint_delta([self._stint_lap(lap, spoiled, sector_count) for lap in mine]),
                tuple(mine), until))
        return out

    @staticmethod
    def _stint_lap(lap, spoiled: set, sector_count: int) -> StintLap:
        timed = lap.sectors or {}
        ms = tuple(timed.get("ms") or (None,) * sector_count)
        flags = timed.get("flags") or [()] * len(ms)
        at_stop = (lap.run, lap.lap_number) in spoiled
        pit_seen = any("pit" in f for f in flags)
        reasons = []
        for index, sector_flags in enumerate(flags):
            if lap.excluded:
                reasons.append("left out")
            elif lap.kind == tyre_rules.PIT or "pit" in sector_flags or (at_stop and not pit_seen):
                reasons.append("pit")
            elif "off" in sector_flags:
                reasons.append("off")
            elif lap.kind == KIND_START and index == 0:
                reasons.append("start")
            else:
                reasons.append("")
        return StintLap(lap.lap_number, ms, tuple(reasons))

    def _read_race_length(self, packet) -> None:
        """the game says how many laps a lap race is, from the grid on; 0 in a timed race."""
        laps = packet.total_laps
        if laps <= 0 or laps == self.config.race_laps or packet.loading or self.clock.status == ENDED:
            return
        payload = {"by": "game"}
        if self.config.race_laps is not None:
            payload["was"] = self.config.race_laps
        self.store.set_race_laps(self.session_id, laps, payload, self.clock.elapsed_ms())
        self.config = self.store.session(self.session_id).config
        self._notify(f"race: {laps} laps, as the game reports")

    # the reference lap

    def _choose_reference(self, fresh: dict | None = None) -> None:
        """set the lap in progress against the fastest lap of this session on the compound now
        on the car, of those that count and were seen whole. a session is one car's. once the
        track has been said to be dry or wet, a lap in the one is no lap to beat in the other.

        a new run on a compound keeps the best on it. a compound with no such lap yet has
        nothing to be set against, whatever was driven on another. where no tyres were ever
        entered, the laps are all of one compound. a lap the driver chose comes before all this.

        fresh holds the trace of a lap just recorded, by lap number, to save
        reading it back.
        """
        stored = self.store.laps(self.session_id)
        traced = self.store.traced_laps(self.session_id)
        sets = self.store.tyre_sets(self.session_id)
        counted = tyre_rules.pace_laps(stored, sets, self.store.pit_stops(self.session_id))
        eligible = [lap for lap, seen in zip(stored, counted)
                    if seen.kind == pace_calc.NORMAL and not lap.excluded and not lap.barred
                    and lap.ticks
                    and lap.duration_ms is not None and lap.id in traced
                    and "pit" not in sum((lap.sectors or {}).get("flags") or [], [])]
        eligible.sort(key=lambda lap: (lap.duration_ms, lap.id))
        chosen = self._chosen_reference(eligible)
        self.reference_chosen = chosen is not None
        if chosen is not None:
            if self._reference_lap is None or self._reference_lap.id != chosen[0].id or self._live is None:
                self._reference_lap, self._live = chosen[0], LiveDelta(chosen[1])
                self._behind_ticks = None
            self.reference_session = chosen[2] if chosen[2] != self.session_id else None
            return
        self.reference_session = None
        self.beat_on = tyre_rules.compound_on(sets, *lap_in_progress(self.store, self.session_id))
        # and in the wet only a lap in the wet, in the dry only one in the dry
        entries = [e for e in self.store.conditions(self.session_id) if e.kind == "track"]
        self.beat_surface = self.conditions_now().get(SURFACE) if entries else None
        on_these = [lap for lap in eligible
                    if tyre_rules.compound_on(sets, lap.run, lap.lap_number) == self.beat_on
                    and (not entries or self.conditions_at(lap.run, lap.lap_number, entries)
                         .get(SURFACE) == self.beat_surface)]
        self.beat_elsewhere = len(on_these) < len(eligible)
        for best in on_these:
            if self._reference_lap is not None and best.id == self._reference_lap.id:
                self._reference_lap = best
                return
            trace = (fresh or {}).get(best.lap_number) if stored and best is stored[-1] else None
            try:
                reference = ReferenceLap.of(trace or self.store.lap_trace(best.id), best.ticks)
            except ValueError:
                # too many of its packets were lost: the next fastest
                continue
            self._reference_lap, self._live = best, LiveDelta(reference)
            self._behind_ticks = None
            return
        self._reference_lap = self._live = self._behind_ticks = None

    def laps_marked(self) -> None:
        """what some lap counts as has changed: the lap to beat is chosen again."""
        self._choose_reference()

    def set_reference(self, lap_id: int | None) -> None:
        """the lap to beat, said by the driver: any lap of any session that was kept packet by
        packet. None goes back to the fastest lap here on these tyres. kept with the session."""
        if lap_id is None:
            self._chosen = None
        else:
            self._take_as_reference(int(lap_id))
        self.store.log_event(self.session_id, "reference_chosen", {
            "lap_id": None if self._chosen is None else self._chosen[0].id,
            "session": None if self._chosen is None else self._chosen[2]},
            self.clock.real_elapsed_ms())
        self._choose_reference()
        if self.on_change is not None and self._chosen is not None:
            lap = self._chosen[0]
            self.on_change(f"the lap to beat is now lap {lap.lap_number} of session {self._chosen[2]}")

    def _take_as_reference(self, lap_id: int) -> None:
        found = self.store.lap(lap_id)
        trace = None if found is None else self.store.lap_trace(lap_id)
        if trace is None or not found[0].ticks or found[0].duration_ms is None:
            raise ValueError(f"lap {lap_id} was not timed and kept whole, so it cannot be the lap to beat")
        lap, session_id = found
        # raises when too little of the lap was seen to follow it
        self._chosen, self._chosen_proven = (lap, ReferenceLap.of(trace, lap.ticks), session_id), False

    def _chosen_reference(self, laps: list) -> tuple | None:
        """the lap the driver chose, unless it turns out not to be on the road driven here:
        checked against the first lap of this session that can be, and not again."""
        if self._chosen is None or self._chosen_proven or self._chosen[2] == self.session_id:
            return self._chosen
        for lap in laps:
            try:
                own = ReferenceLap.of(self.store.lap_trace(lap.id), lap.ticks)
            except ValueError:
                continue
            self._chosen_proven = True
            if not same_road(own, self._chosen[1]):
                self.store.log_event(self.session_id, "reference_dropped", {
                    "lap_id": self._chosen[0].id, "session": self._chosen[2], "chosen": True,
                    "why": "not the road the laps here are driven on"},
                    self.clock.real_elapsed_ms())
                self.store.log_event(self.session_id, "reference_chosen", {"lap_id": None, "session": None},
                                     self.clock.real_elapsed_ms())
                self._chosen = None
                if self.on_change is not None:
                    self.on_change("the lap chosen as the lap to beat was not driven on this road, "
                                   "so the fastest lap here on these tyres is the one to beat")
            break
        return self._chosen

    def _follow_reference(self, sample: TelemetrySample) -> None:
        ticks = self.laps.current_lap_ticks(sample.packet.packet_id)
        x, _, z = sample.packet.position
        began = self.laps.lap_started_packet_id
        if began != self._lap_origin_of:
            # only a lap caught as it begins has a known beginning
            self._lap_origin_of = began
            self._lap_origin = (x, z) if ticks is not None and ticks <= 1 + sample.missed_before \
                else None
        if self._live is None:
            return
        began = self._began_at()
        behind = None if ticks is None or began is None else self._live.update(ticks, x, z, began)
        # the pit lane runs beside the track, close enough to be taken for it
        self._behind_ticks = None if self._lane.in_pit else behind
        beside = self._beside_reference()
        if beside is not None:
            on_it = behind is not None and not self._lane.in_pit
            beside.update(self._live.here if on_it else None, sample.packet)

    def _beside_reference(self) -> Beside | None:
        """the reference lap read beside the lap being driven: made once for each reference,
        from its trace."""
        if self._live is None or self._reference_lap is None:
            self._beside = None
            return None
        if self._beside is None or self._beside_of is not self._live:
            self._beside_of = self._live
            trace = self.store.lap_trace(self._reference_lap.id)
            self._beside = None if trace is None else Beside(trace)
        return self._beside

    def beside(self) -> dict | None:
        """what the lap to beat did at the place the car is, and what is coming; None with
        no lap to beat, off its road, or in the pit lane."""
        return None if self._beside is None or self._live is None else self._beside.now()

    def _began_at(self) -> float | None:
        """how far into the reference lap the lap in progress began: 0 at the line; None
        when it began off the reference lap's road. worked out once for each lap and
        reference. a lap not caught as it began is taken to be from the line."""
        if self._live is None:
            return None
        if self._lap_origin is None:
            return 0.0
        key = (self._lap_origin_of, id(self._live))
        if self._lap_began is None or self._lap_began[0] != key:
            self._lap_began = (key, began_at(self._live.reference, *self._lap_origin))
        return self._lap_began[1]

    def behind_ms(self) -> int | None:
        """behind the reference lap at this place, on the session's clock; negative when ahead."""
        if self._behind_ticks is None:
            return None
        return round(self._behind_ticks * Fraction(1001, 60) * self.clock.rate)

    def delta(self) -> dict | None:
        """the lap in progress and the last lap against the reference lap; None without one.

        sectors are the game's where the layout is calibrated, the tracker's
        own otherwise. only sectors finished on the lap in progress are given.
        """
        self._choose_reference()
        reference = self._reference_lap
        if reference is None:
            return None
        out = {"reference": {"lap_id": reference.id, "run": reference.run,
                             "lap": reference.lap_number, "ms": reference.duration_ms,
                             # the session it is from when that is another one
                             "session": self.reference_session,
                             # whether the driver said it is the lap to beat
                             "chosen": self.reference_chosen,
                             # the compound it is the best of; None where none was entered
                             "compound": None if self.reference_chosen else self.beat_on},
               "behind_ms": self.behind_ms(), "sectors": [], "last": None,
               # how far round the reference lap this lap began, as a share of it, when
               # that was not at the line: the time is then over the road driven since
               "began": None}
        began = self._began_at()
        if began:
            out["began"] = round(began / self._live.reference.lap_ticks, 4)
        line, timer = self._line, self._sectors
        mine = (reference.sectors or {}).get("ms")
        if line is None or timer is None or not mine or len(mine) != line.sectors or None in mine:
            return out

        def grouped(ms: tuple) -> tuple:
            # whole game sectors only, where there are any
            if not line.groups:
                return ms
            sums, at = [], 0
            for size in line.groups:
                if at + size > len(ms):
                    break
                part = ms[at:at + size]
                sums.append(None if None in part else sum(part))
                at += size
            return tuple(sums)

        rate = self.clock.rate
        out["sectors"] = [None if now is None else round((now - then) * rate)
                          for now, then in zip(grouped(timer.so_far()), grouped(tuple(mine)))]
        run, current = lap_in_progress(self.store, self.session_id)
        last = next((lap for lap in reversed(self.store.laps(self.session_id))
                     if lap.run == run and lap.lap_number == current - 1), None)
        if last is not None and not self.reference_chosen and self.beat_on != tyre_rules.compound_on(
                self.store.tyre_sets(self.session_id), last.run, last.lap_number):
            # the last lap was on the tyres before these
            last = None
        ms = (last.sectors or {}).get("ms") if last is not None else None
        if ms and len(ms) == line.sectors and last.duration_ms is not None:
            shown = self._as_shown(tuple(ms), last.duration_ms)
            against = self._as_shown(tuple(mine), reference.duration_ms)
            out["last"] = {
                "lap_id": last.id, "lap": last.lap_number, "is_reference": last.id == reference.id,
                "ms": last.duration_ms - reference.duration_ms,
                "sectors": [None if a is None or b is None else a - b
                            for a, b in zip(shown, against)]}
        return out

    def _as_shown(self, ms: tuple, lap_ms: int | None) -> list:
        """one lap's sectors as the dashboard gives them: the game's where known."""
        line = self._line
        if line.groups:
            return self._as_the_game_times(line.grouped(ms), lap_ms)
        return [None if part is None else int(part * self.clock.rate) for part in ms]

    def sector_table(self) -> dict | None:
        """sector times for looking back at a session: the game's sectors where they are
        known for this layout, the tracker's own gates where not. None with no racing line."""
        game = self.sector_times()
        if game is not None:
            return {"game": True, **game}
        line = self._line
        if line is None:
            return None
        spoiled = tyre_rules.spoiled_laps(self.store.tyre_sets(self.session_id),
                                          self.store.pit_stops(self.session_id))
        rate = self.clock.rate
        rows, best = [], [None] * line.sectors
        for lap in self.store.laps(self.session_id):
            timed = (lap.sectors or {}).get("ms")
            if not timed or len(timed) != line.sectors:
                continue
            clean = [not reason for reason in self._sectors_left_out(lap, spoiled)]
            shown = [None if ms is None else round(ms * rate) for ms in timed]
            for index, (ms, counts) in enumerate(zip(shown, clean)):
                if ms is not None and counts and (best[index] is None or ms < best[index]):
                    best[index] = ms
            rows.append({"run": lap.run, "number": lap.lap_number, "ms": shown, "clean": clean})
        return {"game": False, "laps": rows, "best_ms": best,
                "theoretical_best_ms": None if None in best else sum(best)}

    def _sectors_left_out(self, lap, spoiled: set) -> tuple:
        """why each sector of a lap is no best of its sector, "" where it may be. a lap that
        left the road somewhere, with no sector to put it in, is the best of none."""
        reasons = self._stint_lap(lap, spoiled, self._line.sectors).left_out
        return ("off",) * len(reasons) if lap.barred and "off" not in reasons else reasons

    def sector_times(self) -> dict | None:
        """each lap's times through the game's own sectors, on the session's clock.

        None where the game's sectors are not known for this layout. a sector
        that the pit lane, the start or an excursion touched is timed but does
        not count towards the best.
        """
        line = self._line
        if line is None or not line.groups:
            return None
        sets = self.store.tyre_sets(self.session_id)
        stops = self.store.pit_stops(self.session_id)
        spoiled = tyre_rules.spoiled_laps(sets, stops)
        rows, best = [], [None] * len(line.groups)
        for lap in self.store.laps(self.session_id):
            timed = line.grouped(tuple((lap.sectors or {}).get("ms") or ()))
            if timed is None:
                continue
            reasons = self._sectors_left_out(lap, spoiled)
            clean, at = [], 0
            for size in line.groups:
                clean.append(not any(reasons[at:at + size]))
                at += size
            shown = self._as_the_game_times(timed, lap.duration_ms)
            for index, (ms, counts) in enumerate(zip(shown, clean)):
                if ms is not None and counts and (best[index] is None or ms < best[index]):
                    best[index] = ms
            rows.append({"run": lap.run, "number": lap.lap_number, "ms": shown, "clean": clean})
        return {"groups": list(line.groups), "laps": rows, "best_ms": best,
                "theoretical_best_ms": None if None in best else sum(best)}

    def _as_the_game_times(self, timed: tuple, lap_ms: int | None) -> list:
        """one lap's game sectors as the game itself would show them.

        the tracker starts a lap on the packet where the lap counter goes up.
        the game's lap clock already reads one packet there, so its first
        sector is one packet longer. its last sector is what is left of its
        lap time, which is finer than a packet.
        """
        shown = [None if ms is None else int(ms * self.clock.rate) for ms in timed]
        if None in shown or len(shown) < 2:
            return shown
        packet_ms = round(TICK_S * 1000 * self.clock.rate)
        shown[0] += packet_ms
        shown[-1] -= packet_ms
        if lap_ms is not None and abs(lap_ms - sum(shown)) <= packet_ms:
            shown[-1] += lap_ms - sum(shown)
        return shown

    def suggested_tyre_life(self) -> tuple[int, str] | None:
        """a stint length for the compound now fitted that the pace recorded on it points to."""
        stints = self.stints()
        now = next((s for s in stints if s.current), None)
        if now is None or now.compound is None:
            return None
        entered = self.store.session(self.session_id).tyre_life.get(now.compound)
        earlier = tuple(s.delta.fading_since for s in stints
                        if s.run == now.run and s.from_lap < now.from_lap
                        and s.compound == now.compound and s.delta.fading_since is not None)
        return suggested_life(len(now.delta.laps), entered, now.delta.fading_since, earlier)

    def set_times(self) -> dict[int, int | None]:
        """race time spent on each set of tyres, on the session clock, by tyre set id.

        a set runs from the end of the lap before its first to the end of its
        last lap, or to now for the set on the car.
        """
        laps = self.store.laps(self.session_id)
        sets = sorted(self.store.tyre_sets(self.session_id), key=lambda s: (s.run, s.from_lap))
        run, current = lap_in_progress(self.store, self.session_id)
        ended = {(lap.run, lap.lap_number): lap.completed_elapsed_ms for lap in laps}
        now = self.clock.real_elapsed_ms()
        times = {}
        for position, tyre_set in enumerate(sets):
            if tyre_set.run == run and tyre_set.from_lap > current:
                # waiting for a lap that has not begun
                times[tyre_set.id] = 0
                continue
            start = 0 if (tyre_set.run, tyre_set.from_lap) == (1, 1) \
                else ended.get((tyre_set.run, tyre_set.from_lap - 1))
            later = [s.from_lap for s in sets[position + 1:] if s.run == tyre_set.run]
            if later:
                end = ended.get((tyre_set.run, later[0] - 1))
            elif tyre_set.run == run and self.clock.status == RUNNING:
                end = now
            else:
                mine = [ms for (lap_run, number), ms in ended.items()
                        if lap_run == tyre_set.run and number >= tyre_set.from_lap and ms is not None]
                end = max(mine, default=None)
            times[tyre_set.id] = None if start is None or end is None \
                else max(0, self.clock.scale(end) - self.clock.scale(start))
        return times

    def stint(self, outlook: Outlook, fuel_level: float | None,
              fuel_capacity: float | None) -> StintOutlook:
        """fuel range, tyre life and the next stop, given the outlook and the fuel in the tank."""
        racing = outlook.status == RUNNING and not outlook.finished
        laps_to_go = None
        if racing and outlook.prediction is not None:
            laps_to_go = outlook.prediction.race_additional_laps
        return self._stint(racing, laps_to_go, fuel_level, fuel_capacity)

    def stop_now(self, outlook: Outlook, stint: StintOutlook, fuel_level: float | None,
                 fuel_capacity: float | None) -> StopNow | None:
        """the fuel to leave the pits with and the tyres to fit; None outside a race."""
        if outlook.status != RUNNING or outlook.finished or self.config.mode != RACE \
                or self.warm_up:
            self._stop_per_lap = None
            return None
        at_it = self.at_a_stop
        per_lap = stint.fuel_use.per_lap
        if at_it:
            # the line is often crossed in the pit lane, and the lap that ends there would
            # move the figure while it is being read
            if self._stop_per_lap is None:
                self._stop_per_lap = per_lap
            per_lap = self._stop_per_lap
        else:
            self._stop_per_lap = None
        laps_to_go = None if outlook.prediction is None \
            else outlook.prediction.race_additional_laps
        fuel = None if fuel_level is None else stop_fuel(
            fuel_level, fuel_capacity or 0.0, per_lap, laps_to_go, self.lap_fraction(), at_it)

        run, current = lap_in_progress(self.store, self.session_id)
        sets = [s for s in self.store.tyre_sets(self.session_id) if s.run == run]
        # on the track the stop spoken of is at the end of this lap, whatever part of it is left
        from_lap = self.lap_for_new_tyres() if at_it else current + 1
        later = [s for s in sets if s.from_lap >= from_lap and s.from_lap > 1]
        chosen = max(later, key=lambda s: s.from_lap, default=None)
        before = tyre_rules.fitted([s for s in sets if s is not chosen], run, from_lap)
        usable = self.settings.usable_tyres
        left = stint.required_left
        if left and chosen is not None:
            left = tuple(code for code in left if code != chosen.compound)
        last_lap = None if stint.tyres is None else stint.tyres.last_lap
        fit, why = tyre_rules.to_fit(left, last_lap, stint.final_lap, usable)
        return StopNow(at_it, fuel, per_lap, fit, why, chosen, from_lap,
                       tyre_rules.assumed(usable, None if before is None else before.compound))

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
        if use.per_lap is None and self.config.expected_fuel_per_lap is not None:
            # nothing measured yet: the figure brought from practice stands in
            use = FuelUse(self.config.expected_fuel_per_lap, 0, None, None, use.refuelled_on)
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
