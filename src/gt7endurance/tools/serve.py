"""the tracker as a process another program drives.

    python -m gt7endurance.tools.serve

run from the project folder. it reads one json command per line on stdin and
writes one json message per line on stdout: a full "state" message every
second while a session is attached, plus "notice", "reply" and "error"
messages. this is what the dashboard app talks to. closing stdin stops the
process and leaves a running session running, to be resumed later.

while it runs it also serves a page for a phone on the same network
(web/share.py). the address is in each state message under "share". the phone
can see everything and change one thing, the tyres.

commands (fields in brackets are optional):
    {"cmd": "new", "ip": ..., ["minutes": ...], ["laps": ...], ["expected_lap_ms"], ["rolling_window"],
     ["planned_pit_losses_ms"], ["start_now"], ["compound"], ["settings"], ["tyre_life"]}
    {"cmd": "resume", "ip": ...}
    {"cmd": "end"}
    {"cmd": "adjust", "delta_ms": ...}
    {"cmd": "mark", "lap_id": ..., ["kind"], ["excluded"], ["reason"]}
    {"cmd": "pit", "duration_ms": ...}
    {"cmd": "tyres", "compound": ..., ["from_lap"]}
    {"cmd": "tyres_move", "tyre_set_id": ..., "from_lap": ...}
    {"cmd": "tyres_remove", "tyre_set_id": ...}
    {"cmd": "tyre_life", "compound": ..., "laps": ... or null}
    {"cmd": "settings", "settings": {...}, ["tyre_life": {compound: laps or null}]}
    {"cmd": "track", "track_id": ...}
    {"cmd": "catalog"}
    {"cmd": "trace", "lap_id": ..., ["id"]}
    {"cmd": "discover"}
    {"cmd": "console", "ip": ...}

catalog answers with a "catalog" message listing every track in the car and
track database, for the driver to pick from when the track is not recognised.

trace answers with a "trace" message: every packet of that lap, as columns of
packets since the lap began, position, speed in m/s, engine speed, throttle and
brake (0 to 255) and gear. between states a "live" message carries the delta to
the reference lap whenever it has moved.

discover looks for consoles on the network (telemetry/discover.py) and answers
with a "consoles" message a couple of seconds later. console points the
running session at another address, for when the console's address changed.

settings are the game's race settings, as tracking/settings.py lists them.
    {"cmd": "calc", "id": ..., ["pace_ms"], ["laps"], ["pit_losses_ms"]}
"""

import asyncio
import ipaddress
import json
import sys
import time
from fractions import Fraction
from pathlib import Path

from gt7endurance import __version__
from gt7endurance.power import KeepAwake
from gt7endurance.calc import pace as pace_calc
from gt7endurance.calc.prediction import (
    Prediction, RaceState, predict, predict_laps, required_pace_ms,
)
from gt7endurance.storage.store import SessionConfig, Store
from gt7endurance.telemetry import TelemetryPipeline, TelemetryReceiver, asked_for, data_age_ns
from gt7endurance.telemetry.protocol import KINDS_BY_SIZE
from gt7endurance.telemetry import discover
from gt7endurance.telemetry.capture import CaptureWriter
from gt7endurance.tracking.clock import RUNNING
from gt7endurance import catalog
from gt7endurance.tracking import tyres as tyre_rules
from gt7endurance.tracking.session import SessionTracker, lap_in_progress
from gt7endurance.tracking.settings import parse as parse_settings
from gt7endurance.web.share import ShareServer, lan_address

DATABASE = Path("data") / "sessions.db"
CAPTURES = Path("data") / "captures"
STATE_INTERVAL_S = 1.0
# the live delta is sent between states, ten times a second, when it has moved
LIVE_INTERVAL_S = 0.1
LAP_KINDS = ("normal", "pit", "start")
# the state carries this many laps of game-sector times; the bests are of the whole session
SECTOR_LAPS_SENT = 20


def recent(times: dict | None) -> dict | None:
    return times and {**times, "laps": times["laps"][-SECTOR_LAPS_SENT:]}
PHONE_COMMANDS = ("tyres", "tyres_move", "tyres_remove")


def emit(message: dict) -> None:
    print(json.dumps(message), flush=True)


def capture_path(session_id: int, folder: Path = CAPTURES) -> Path:
    """a file name not yet used: two attachments can fall in the same second."""
    folder.mkdir(parents=True, exist_ok=True)
    stem = time.strftime(f"session-{session_id}-%Y%m%d-%H%M%S")
    path, extra = folder / f"{stem}.gt7cap", 1
    while path.exists():
        extra += 1
        path = folder / f"{stem}-{extra}.gt7cap"
    return path


def checked_address(ip) -> str:
    try:
        return str(ipaddress.IPv4Address(str(ip).strip()))
    except ValueError:
        raise ValueError(f"the console's address must be four numbers separated by dots, "
                         f"like 192.168.1.42, not {str(ip)!r}") from None


def ms(value) -> int | None:
    return None if value is None else round(value)


def prediction_dict(p: Prediction | None) -> dict | None:
    if p is None:
        return None
    return {
        "pace_ms": ms(p.pace_ms),
        "laps_before_time_runs_out": p.additional_laps,
        "total_before_time_runs_out": p.projected_total_laps,
        "laps_to_go": p.race_additional_laps,
        "total_at_flag": p.race_total_laps,
        "current_lap_completes": p.current_lap_completes,
        "lap_in_progress_at_expiry": p.lap_in_progress_at_expiry,
        "overrun_ms": ms(p.overrun_ms),
        "time_to_last_lap_ms": ms(p.time_to_last_lap_ms),
        "pit_loss_ms": p.pit_loss_ms,
        "assumptions": list(p.assumptions),
    }


class Server:
    """the tracker, driven by json commands and answering with json messages.

    folder is where sessions and recordings are kept; send is what each message
    is handed to. by default that is this folder and standard output, which is
    how the dashboard app runs it. the downloadable app (tools/app.py) keeps the
    data in the user's own folder and passes the messages on to browsers.
    """

    def __init__(self, folder: Path | None = None, send=emit):
        self.database = DATABASE if folder is None else folder / DATABASE
        self.captures = CAPTURES if folder is None else folder / CAPTURES
        self.emit = send
        self.database.parent.mkdir(parents=True, exist_ok=True)
        self.store = Store(self.database)
        self.session: SessionTracker | None = None
        self.receiver: TelemetryReceiver | None = None
        self.receiver_task: asyncio.Task | None = None
        self.capture: CaptureWriter | None = None
        self.dirty = asyncio.Event()
        self.share = ShareServer(lambda: {"seq": self.seq, "state": self.last_state},
                                 action=self.phone_action)
        self.share_url: str | None = None
        self.last_state: dict | None = None
        self.seq = 0
        self.packets_noted = None
        self.console_ip: str | None = None
        self.searching: asyncio.Task | None = None
        self.awake = KeepAwake()

    # lifecycle

    def hello(self) -> dict:
        """what a newly connected dashboard is told first: is a session still running?

        a session waiting for the race to start counts too while this process
        is following it, so that a dashboard opened again picks it up.
        """
        running = self.store.running_session()
        if running is None and self.session is not None and self.receiver is not None:
            running = self.store.session(self.session.session_id)
        return {
            "type": "hello",
            "version": __version__,
            "catalog": catalog.revision(),
            "share_port": self.share.port,
            "running_session": None if running is None else {
                "id": running.id, "car": running.config.car or None,
                "track": running.config.track or None, "duration_ms": running.config.duration_ms,
                "laps": len(self.store.laps(running.id)),
            },
        }

    async def start(self) -> None:
        await self.share.start()
        self.ticker = asyncio.create_task(self.tick())
        self.pulser = asyncio.create_task(self.pulse())

    async def close(self) -> None:
        self.ticker.cancel()
        self.pulser.cancel()
        await self.detach()
        self.awake.release()
        await self.share.stop()

    async def run(self) -> None:
        await self.start()
        self.emit(self.hello())
        try:
            await self.read_commands()
        finally:
            await self.close()

    async def read_commands(self) -> None:
        loop = asyncio.get_running_loop()
        reader = asyncio.StreamReader()
        await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin)
        while line := await reader.readline():
            if line.strip():
                await self.command(line)

    async def command(self, line: bytes | str | dict) -> None:
        """carry out one command. a command that fails is answered with an error message."""
        command = {}
        try:
            command = line if isinstance(line, dict) else json.loads(line)
            await self.handle(command)
        except Exception as exc:
            known = command if isinstance(command, dict) else {}
            self.emit({"type": "error", "cmd": known.get("cmd"), "id": known.get("id"),
                       "message": str(exc) or exc.__class__.__name__})
        self.dirty.set()

    async def pulse(self) -> None:
        """the live delta, more often than the state: it is the one figure read at a glance."""
        sent = None
        while True:
            await asyncio.sleep(LIVE_INTERVAL_S)
            behind = None
            if self.session is not None and self.receiver is not None:
                try:
                    behind = self.session.behind_ms()
                except Exception:
                    behind = None
            if behind != sent:
                sent = behind
                self.emit({"type": "live", "behind_ms": behind})

    async def tick(self) -> None:
        while True:
            try:
                await asyncio.wait_for(self.dirty.wait(), timeout=STATE_INTERVAL_S)
            except asyncio.TimeoutError:
                pass
            self.dirty.clear()
            self.seq += 1
            if self.session is not None:
                if self.capture is not None:
                    self.capture.flush()
                # a failure to describe the session must not stop the dashboard updating
                try:
                    self.last_state = self.state()
                    self.note_packets(self.last_state["link"])
                except Exception as error:
                    self.emit({"type": "error", "cmd": "state", "id": None,
                               "message": f"could not work out the state: {error!r}"})
                    continue
                self.emit(self.last_state)

    def note_packets(self, link: dict) -> None:
        """write down which packet the game sends and which was asked for, whenever either changes."""
        now = (link["packet"], link["asking"])
        if link["packet"] is None or now == self.packets_noted:
            return
        self.packets_noted = now
        self.store.log_event(self.session.session_id, "packets",
                             {"arriving": link["packet"], "asked": link["asking"]},
                             self.session.clock.elapsed_ms() if self.session.clock.status == RUNNING
                             else None)

    async def attach(self, session: SessionTracker, ip: str) -> None:
        # refused here, before the receiver, so a mistyped address is an error and not a silence
        ip = checked_address(ip)
        self.packets_noted = None
        # the new capture file is opened first: if it cannot be, what is attached now stays
        capture = CaptureWriter(capture_path(session.session_id, self.captures))
        await self.detach()
        self.session = session
        self.console_ip = ip
        self.capture = capture
        address = lan_address(ip)
        self.share_url = f"http://{address}:{self.share.port}" if address and self.share.port else None
        session.on_change = lambda text: (self.emit({"type": "notice", "message": text}),
                                               self.dirty.set())
        session.on_lap = lambda lap: self.dirty.set()
        self.receiver = TelemetryReceiver(ip, TelemetryPipeline(on_sample=session.on_sample),
                                          on_datagram=self.capture.write, **asked_for())
        self.receiver_task = asyncio.create_task(self.receiver.run())
        if self.awake.how is None and self.awake.hold() is None:
            self.emit({"type": "notice", "message": "this computer could not be kept awake from "
                       "here: set it not to sleep while the race is on"})

    async def detach(self) -> None:
        if self.receiver is not None:
            self.receiver.stop()
            await self.receiver_task
        if self.capture is not None:
            self.capture.close()
        self.receiver = self.receiver_task = self.capture = None

    # commands

    async def handle(self, command: dict) -> None:
        name = command.get("cmd")
        handler = getattr(self, f"cmd_{name}", None) if isinstance(name, str) else None
        if handler is None:
            raise ValueError(f"unknown command: {name}")
        await handler(command)

    async def phone_action(self, command: dict) -> None:
        if command.get("cmd") not in PHONE_COMMANDS:
            raise ValueError("only the tyres can be changed from a phone")
        await self.handle(command)
        self.dirty.set()

    async def cmd_new(self, c: dict) -> None:
        running = self.store.running_session()
        if running is not None:
            raise ValueError(f"session {running.id} is still running; resume or end it first")
        # a race is timed, or a set number of laps. given neither, a lap race still gets its
        # length from the game; a timed one is recorded without a projection
        minutes = float(c.get("minutes") or 0)
        config = SessionConfig(
            duration_ms=round(minutes * 60_000) if minutes else None,
            race_laps=int(c["laps"]) if c.get("laps") else None,
            expected_lap_ms=c.get("expected_lap_ms"),
            rolling_window=int(c.get("rolling_window", 5)),
            planned_pit_losses_ms=tuple(c.get("planned_pit_losses_ms", ())),
        )
        if c.get("compound") and c["compound"] not in tyre_rules.COMPOUNDS:
            raise ValueError(f"compound must be one of {', '.join(tyre_rules.COMPOUNDS)}")
        # refused before anything is created, so a bad setting does not leave a session behind
        settings = parse_settings(c.get("settings"))
        tyre_life = self.checked_tyre_life(c.get("tyre_life"))
        session = SessionTracker.create(self.store, config)
        session.set_settings(settings.as_dict())
        for code, laps in tyre_life.items():
            if laps is not None:
                session.set_tyre_life(code, laps)
        if c.get("compound"):
            session.set_tyres(c["compound"], 1)
        if c.get("start_now"):
            session.start()
        await self.attach(session, c["ip"])

    async def cmd_resume(self, c: dict) -> None:
        running = self.store.running_session()
        following = self.session is not None and self.receiver is not None
        if following and checked_address(c["ip"]) == self.console_ip \
                and (running is None or running.id == self.session.session_id):
            # already being followed at that address: a dashboard that was reopened
            return
        if running is None:
            raise ValueError("no session is running")
        await self.attach(SessionTracker.resume(self.store, running.id), c["ip"])

    async def cmd_discover(self, c: dict) -> None:
        if self.searching is not None and not self.searching.done():
            return
        self.searching = asyncio.create_task(self.discover())

    async def discover(self) -> None:
        """look for consoles without holding up other commands, and say what answered."""
        try:
            # a receiver holds the telemetry port, so only the consoles' own answer is asked for
            attached = self.receiver is not None
            result = await discover.search(
                also=(self.console_ip,) if self.console_ip else (),
                telemetry_port=None if attached else discover.TELEMETRY_PORT)
            self.emit({"type": "consoles", **result.as_dict(), "current": self.console_ip,
                       "asked_for_telemetry": not attached})
        except Exception as error:
            self.emit({"type": "error", "cmd": "discover", "id": None,
                       "message": f"could not search the network: {error}"})

    async def find(self, also: tuple = ()) -> dict:
        """search the network for consoles and answer with what was found, as tools/find.py does."""
        # a receiver holds the telemetry port, so only the consoles' own answer is asked for
        attached = self.receiver is not None
        result = await discover.search(
            also=tuple(checked_address(address) for address in also),
            telemetry_port=None if attached else discover.TELEMETRY_PORT)
        return result.as_dict()

    async def cmd_console(self, c: dict) -> None:
        session = self.require_session()
        ip = checked_address(c["ip"])
        if ip == self.console_ip:
            return
        # the same path as reopening the app mid-race: what is stored carries the session over
        await self.attach(SessionTracker.resume(self.store, session.session_id), ip)
        self.emit({"type": "notice", "message": f"now listening to the console at {ip}"})

    async def cmd_end(self, c: dict) -> None:
        session = self.require_session()
        if session.clock.status == RUNNING:
            session.end()
        self.emit(self.state())
        await self.detach()
        self.awake.release()
        self.session = None
        self.last_state = None
        self.emit({"type": "notice", "message": "session ended"})

    async def cmd_adjust(self, c: dict) -> None:
        self.require_session().adjust_clock(int(c["delta_ms"]))

    async def cmd_mark(self, c: dict) -> None:
        session = self.require_session()
        lap_id = int(c["lap_id"])
        if lap_id not in {lap.id for lap in self.store.laps(session.session_id)}:
            raise ValueError(f"lap {lap_id} is not in this session")
        reason = str(c.get("reason", "marked in the dashboard"))
        if "kind" in c:
            if c["kind"] not in LAP_KINDS:
                raise ValueError(f"kind must be one of {', '.join(LAP_KINDS)}")
            self.store.set_lap_kind(lap_id, c["kind"], reason)
        if "excluded" in c:
            self.store.set_lap_excluded(lap_id, bool(c["excluded"]), reason)

    async def cmd_trace(self, c: dict) -> None:
        """one lap's trace, every packet of it, for comparing laps and for export."""
        session = self.require_session()
        lap_id = int(c["lap_id"])
        lap = next((l for l in self.store.laps(session.session_id) if l.id == lap_id), None)
        if lap is None:
            raise ValueError(f"lap {lap_id} is not in this session")
        trace = self.store.lap_trace(lap_id)
        if trace is None:
            raise ValueError(f"lap {lap.lap_number} was not seen from its start, so it has no trace")
        self.emit({"type": "trace", "id": c.get("id"), "lap_id": lap_id, "run": lap.run,
                   "lap": lap.lap_number, "duration_ms": lap.duration_ms, "ticks": lap.ticks,
                   "missed": trace.missed, "columns": {
                       name: list(getattr(trace, name)) for name in (
                           "ticks", "x", "y", "z", "speed", "rpm", "throttle", "brake", "gear")}})

    async def cmd_pit(self, c: dict) -> None:
        session = self.require_session()
        self.store.add_pit_stop(session.session_id, int(c["duration_ms"]), "manual",
                                started_elapsed_ms=session.clock.real_elapsed_ms())

    async def cmd_tyres(self, c: dict) -> None:
        """the compound the driver says is fitted.

        without a lap it counts from the lap a pit stop now would put it on:
        the next lap when the car is past halfway round, otherwise this one.
        """
        from_lap = int(c["from_lap"]) if c.get("from_lap") is not None else None
        self.require_session().set_tyres(str(c["compound"]), from_lap)

    async def cmd_tyres_move(self, c: dict) -> None:
        self.require_session().move_tyres(int(c["tyre_set_id"]), int(c["from_lap"]))

    async def cmd_tyres_remove(self, c: dict) -> None:
        self.require_session().remove_tyres(int(c["tyre_set_id"]))

    @staticmethod
    def checked_tyre_life(entered: dict | None) -> dict:
        life = {}
        for code, laps in (entered or {}).items():
            if code not in tyre_rules.COMPOUNDS:
                raise ValueError(f"compound must be one of {', '.join(tyre_rules.COMPOUNDS)}")
            life[code] = None if laps in (None, "") else int(laps)
            if life[code] is not None and not 1 <= life[code] <= 999:
                raise ValueError("tyre life must be between 1 and 999 laps")
        return life

    async def cmd_settings(self, c: dict) -> None:
        """the game's race settings, entered or corrected while the session runs."""
        session = self.require_session()
        settings = parse_settings(c.get("settings"))
        tyre_life = self.checked_tyre_life(c.get("tyre_life"))
        session.set_settings(settings.as_dict())
        current = self.store.session(session.session_id).tyre_life
        for code, laps in tyre_life.items():
            if current.get(code) != laps:
                session.set_tyre_life(code, laps)

    async def cmd_tyre_life(self, c: dict) -> None:
        """how many laps the driver expects a set of this compound to last."""
        laps = None if c.get("laps") is None else int(c["laps"])
        self.require_session().set_tyre_life(str(c["compound"]), laps)

    async def cmd_catalog(self, c: dict) -> None:
        """the tracks there are to choose from, for when the car's path names none."""
        tracks = sorted(catalog.tracks().values(), key=lambda t: (t.venue or t.name, t.name))
        self.emit({"type": "catalog", "revision": catalog.revision(), "tracks": [
            {"id": t.id, "name": t.name, "venue": t.venue or t.name, "country": t.country,
             "sectors": t.sectors} for t in tracks]})

    async def cmd_track(self, c: dict) -> None:
        """which layout this is, when two fit what was driven equally well."""
        self.require_session().choose_track(int(c["track_id"]))

    async def cmd_calc(self, c: dict) -> None:
        """what-if answers from the same engine as the live projection."""
        session = self.require_session()
        outlook = self.outlook()
        if outlook.race_laps is not None:
            raise ValueError(f"this race is {outlook.race_laps} laps: the calculator is for timed "
                             "races, where the laps depend on the pace")
        if outlook.remaining_ms is None:
            raise ValueError("the session clock has not started, or no race length was given")
        pits = tuple(int(v) for v in c["pit_losses_ms"]) if "pit_losses_ms" in c else outlook.pits
        current = outlook.current_lap_elapsed_ms
        state = RaceState(outlook.remaining_ms, outlook.completed_laps, current or 0)
        reply = {"type": "reply", "id": c.get("id"), "lap_progress_known": current is not None,
                 "pit_loss_ms": sum(pits)}
        if c.get("pace_ms"):
            reply["at_pace"] = prediction_dict(predict(state, int(c["pace_ms"]), pits))
        if c.get("laps"):
            laps = int(c["laps"])
            before = required_pace_ms(state, laps, pits)
            # at the flag the last lap only has to be under way when the time runs out
            flag = required_pace_ms(state, laps - 1, pits) if laps > 1 else None
            reply["for_laps"] = {
                "laps": laps,
                "pace_to_complete_before_time_runs_out_ms": ms(before),
                "pace_to_count_at_flag_under_ms": ms(flag),
                "any_pace_counts_at_flag": laps == 1,
            }
        self.emit(reply)

    # state

    def require_session(self) -> SessionTracker:
        if self.session is None:
            raise ValueError("no session is attached; send new or resume first")
        return self.session

    def latest_packet_id(self) -> int | None:
        if self.receiver is None:
            return None
        packet = self.receiver.pipeline.state.latest
        return None if packet is None else packet.packet_id

    def outlook(self):
        """the projection, with the fuel in the tank so that stops still needed are counted."""
        packet = self.receiver.pipeline.state.latest if self.receiver else None
        live = packet is not None and self.receiver.status().value == "connected"
        return self.require_session().outlook(
            packet.packet_id if live else None,
            fuel_level=None if packet is None else packet.fuel_level,
            fuel_capacity=None if packet is None else packet.fuel_capacity)

    def state(self) -> dict:
        session = self.session
        receiver = self.receiver
        packet = receiver.pipeline.state.latest if receiver else None
        link_status = receiver.status().value if receiver else "detached"
        live = packet is not None and link_status == "connected"
        outlook = self.outlook()
        stats = receiver.pipeline.stats if receiver else None
        stored = self.store.session(session.session_id)
        laps = self.store.laps(session.session_id)
        tyre_sets = self.store.tyre_sets(session.session_id)
        run, current_lap = lap_in_progress(self.store, session.session_id)
        current_set = tyre_rules.fitted(tyre_sets, run, current_lap)
        lap_fraction = session.lap_fraction()
        pit_stops = self.store.pit_stops(session.session_id)
        pace_laps = tyre_rules.pace_laps(laps, tyre_sets, pit_stops)
        counted = {(l.run, l.lap_number) for l in pace_calc.eligible(pace_laps)}
        traced = self.store.traced_laps(session.session_id)
        at_stop = tyre_rules.spoiled_laps(tyre_sets, pit_stops)
        seen = {(p.run, p.lap_number): p for p in pit_stops if p.source == tyre_rules.TELEMETRY}
        losses = session.stop_losses()
        settings = session.settings
        set_times = session.set_times()
        stints = session.stints()
        shown = next((s for s in stints if s.current), stints[-1] if stints else None)
        suggestion = session.suggested_tyre_life()
        tracks = catalog.tracks()

        def share(value):
            return None if value is None else round(float(value) * 100, 2)
        stop_base, refuel_lps, stop_measured = session.stop_model()
        fitted_so_far = {s.compound for s in tyre_sets
                         if s.run == run and s.from_lap <= current_lap}
        stint = session.stint(outlook, None if packet is None else packet.fuel_level,
                              None if packet is None else packet.fuel_capacity)
        names = tyre_rules.COMPOUNDS

        def compound(lap) -> str | None:
            tyre_set = tyre_rules.fitted(tyre_sets, lap.run, lap.lap_number)
            return None if tyre_set is None else tyre_set.compound

        scenarios = []
        lap_race = outlook.race_laps is not None
        if lap_race and not outlook.finished and outlook.prediction is not None:
            # the laps are settled; what differs with the pace is the time to the flag
            for label, pace in (("Rolling average", outlook.pace.rolling_ms),
                                ("Overall average", outlook.pace.overall_ms),
                                ("Last lap", outlook.pace.last_ms),
                                ("Fastest lap", outlook.pace.fastest_ms)):
                if pace is not None:
                    scenarios.append({"label": label, **prediction_dict(predict_laps(
                        outlook.race_laps - outlook.prediction.race_additional_laps,
                        outlook.race_laps, Fraction(pace), outlook.current_lap_elapsed_ms,
                        outlook.pits))})
        elif outlook.remaining_ms is not None and not outlook.finished:
            state = RaceState(outlook.remaining_ms, outlook.completed_laps,
                              outlook.current_lap_elapsed_ms or 0)
            for label, pace in (("Rolling average", outlook.pace.rolling_ms),
                                ("Overall average", outlook.pace.overall_ms),
                                ("Last lap", outlook.pace.last_ms),
                                ("Fastest lap", outlook.pace.fastest_ms)):
                if pace is not None:
                    scenarios.append({"label": label, **prediction_dict(
                        predict(state, Fraction(pace), outlook.pits))})
            # what recent laps on each compound used so far would give
            for code in dict.fromkeys(s.compound for s in tyre_sets):
                on_code = pace_calc.summarise(
                    [l for l in pace_laps if compound(l) == code],
                    session.config.rolling_window)
                if on_code.rolling_ms is not None:
                    scenarios.append({
                        "label": f"{names.get(code, code)}, last {on_code.rolling_laps}",
                        "compound": code,
                        **prediction_dict(predict(state, on_code.rolling_ms, outlook.pits))})

        return {
            "type": "state",
            "share": {"url": self.share_url, "port": self.share.port},
            "link": {
                "status": link_status,
                "console": self.console_ip,
                "age_ms": None if receiver is None or packet is None else data_age_ns(
                    receiver.pipeline.state.latest_received_ns, receiver.clock_ns()) // 1_000_000,
                "bound": bool(receiver and receiver.local_port),
                "accepted": stats.accepted if stats else 0,
                "missed": stats.missed if stats else 0,
                "rejected": (stats.unsupported_length + stats.bad_magic + stats.invalid)
                if stats else 0,
                "handler_errors": receiver.handler_errors if receiver else 0,
                "last_error": receiver.last_error if receiver else None,
                # which of the game's packets is arriving: C has the lap clock, A does not
                "packet": getattr(KINDS_BY_SIZE.get(receiver.receiving_size if receiver else None),
                                  "name", None),
                # and which the last heartbeat asked for
                "asking": getattr(receiver.asked if receiver else None, "name", None),
                # how this computer is being kept from sleeping; None when it is not
                "kept_awake": self.awake.how,
            },
            "session": {
                "id": session.session_id,
                "status": outlook.status,
                "finished": outlook.finished,
                # a timed race has a duration, a lap race a number of laps; a session may have
                # neither, and then nothing is projected
                "duration_ms": session.config.duration_ms,
                "race_laps": outlook.race_laps,
                "elapsed_ms": outlook.elapsed_ms,
                "remaining_ms": outlook.remaining_ms,
                "car": session.car,
                "car_code": session.car_code,
                "track": session.track,
                # layouts that fit what was driven equally well; the driver picks one
                "track_candidates": [
                    {"id": track_id, "name": tracks[track_id].name}
                    for track_id in session.track_candidates if track_id in tracks],
                "clock_mode": outlook.clock_mode,
                "clock_adjust_ms": stored.clock.adjust_ms,
                "armed_lap_count": session.armed_lap_count,
                "capture_file": str(self.capture.path) if self.capture else None,
            },
            "live": None if packet is None else {
                "is_live": live,
                "lap_count": packet.lap_count,
                "current_lap_ms": outlook.current_lap_elapsed_ms,
                "fuel_level": round(packet.fuel_level, 2),
                "fuel_capacity": round(packet.fuel_capacity, 2),
                "speed_kmh": round(packet.speed_kmh),
                "paused": packet.paused,
                # from where the car leaves the track for the pits to where it rejoins
                "in_pit": session.in_pit,
                # surface temperature, front left, front right, rear left, rear right
                "tyre_temps": [round(t, 1) for t in packet.tyre_temps],
            },
            "laps": [
                {"id": l.id, "run": l.run, "number": l.lap_number, "duration_ms": l.duration_ms,
                 "kind": l.kind, "excluded": l.excluded, "corrected": l.corrected,
                 "source": l.source, "fuel_level": l.fuel_level, "tyre_temps": l.tyre_temps,
                 "compound": compound(l),
                 "at_stop": (l.run, l.lap_number) in at_stop,
                 "counts_for_pace": (l.run, l.lap_number) in counted,
                 # whether every packet of the lap was kept: {"cmd": "trace"} fetches it
                 "traced": l.id in traced}
                for l in laps
            ],
            # entered by the driver, never read from telemetry
            "tyres": {
                "run": run,
                "lap_in_progress": current_lap,
                # estimate from speed: how far round the lap the car is
                "lap_fraction": None if lap_fraction is None else round(lap_fraction, 3),
                "next_from_lap": session.lap_for_new_tyres(),
                "current_set_id": None if current_set is None else current_set.id,
                "sets": [
                    {"id": s.tyre_set.id, "run": s.tyre_set.run, "from_lap": s.tyre_set.from_lap,
                     "compound": s.tyre_set.compound,
                     "name": tyre_rules.COMPOUNDS.get(s.tyre_set.compound, s.tyre_set.compound),
                     "laps": s.laps, "counted_laps": s.counted_laps,
                     "average_ms": ms(s.average_ms), "fastest_ms": s.fastest_ms,
                     "average_temps": None if s.average_temps is None
                     else [round(t, 1) for t in s.average_temps],
                     "temp_laps": s.temp_laps,
                     # race time on the set, on the session clock
                     "time_ms": set_times.get(s.tyre_set.id),
                     # recent laps on the set against its best, and the slope over the set
                     "drop_ms": ms(s.pace.drop_ms),
                     "trend_ms_per_lap": ms(s.pace.trend_ms_per_lap)}
                    for s in tyre_rules.summarise_sets(tyre_sets, laps, pit_stops)
                ],
                # tyres seen to go on at a stop, with no compound entered for them yet
                "unassigned_change_lap": session.unassigned_tyre_change(),
                # a stint length the pace recorded on these tyres points to, for one tap
                "suggested_life": None if suggestion is None else {
                    "laps": suggestion[0], "why": suggestion[1]},
                # laps a set is meant to last, entered per compound
                "life": stored.tyre_life,
                "life_laps": stint.tyre_life_laps,
                "last_lap": None if stint.tyres is None else stint.tyres.last_lap,
                "laps_after_this": None if stint.tyres is None else stint.tyres.laps_after_this,
                "previous_sets": list(stint.previous_sets),
            },
            # estimated from the level at the end of each lap
            "fuel": {
                "per_lap": None if stint.fuel_use.per_lap is None
                else round(stint.fuel_use.per_lap, 3),
                "laps_used": stint.fuel_use.laps_used,
                "lowest": None if stint.fuel_use.lowest is None
                else round(stint.fuel_use.lowest, 3),
                "highest": None if stint.fuel_use.highest is None
                else round(stint.fuel_use.highest, 3),
                "laps_in_tank": None if stint.fuel is None else round(stint.fuel.laps_in_tank, 2),
                "last_lap": None if stint.fuel is None else stint.fuel.last_lap,
                "needed_to_flag": None if stint.fuel is None or stint.fuel.needed_to_flag is None
                else round(stint.fuel.needed_to_flag, 2),
                "short_by": None if stint.fuel is None or stint.fuel.short_by is None
                else round(stint.fuel.short_by, 2),
                # the use per lap that would just reach the flag with no more fuel
                "target_per_lap": None if stint.fuel is None or stint.fuel.target_per_lap is None
                else round(stint.fuel.target_per_lap, 3),
                "needed_one_more": None if stint.fuel is None
                or stint.fuel.needed_one_more is None else round(stint.fuel.needed_one_more, 2),
            },
            # each set of tyres in turn: how lap time has moved over it
            "stints": [
                {"run": s.run, "from_lap": s.from_lap, "compound": s.compound,
                 "tyre_set_id": s.tyre_set_id, "current": s.current, "laps": len(s.delta.laps),
                 "time_ms": set_times.get(s.tyre_set_id),
                 "fading_since": s.delta.fading_since, "fading_by": s.delta.fading_by,
                 "drop_percent": share(s.delta.drop)}
                for s in stints
            ],
            # ahead of or behind the fastest lap seen whole, here and sector by sector
            "delta": session.delta(),
            # each lap through the game's own sectors, where the layout is calibrated
            "sector_times": recent(session.sector_times()),
            # the stint on the car now, sector by sector. each sector is set against the same
            # sector earlier in the stint; left-out sectors carry the reason as their verdict
            "stint_delta": None if shown is None else {
                "run": shown.run, "from_lap": shown.from_lap, "compound": shown.compound,
                "sectors": 0 if session.racing_line is None else session.racing_line.sectors,
                # how many of those make up each of the game's own sectors; empty when the
                # game's are not known for this layout
                "groups": [] if session.racing_line is None else list(session.racing_line.groups),
                "fading_since": shown.delta.fading_since, "fading_by": shown.delta.fading_by,
                "drop_percent": share(shown.delta.drop),
                "laps": [
                    {"lap": lap.lap_number, "stint_lap": lap.stint_lap, "verdict": lap.verdict,
                     "delta_ms": ms(lap.delta_ms), "compared": lap.compared,
                     "cells": [{"ms": cell.ms, "delta_ms": ms(cell.delta_ms),
                                "verdict": cell.verdict} for cell in lap.sectors]}
                    for lap in shown.delta.laps
                ],
            },
            "stint": {
                "final_lap": stint.final_lap,
                "next_stop": None if stint.next_stop is None else {
                    "by_lap": stint.next_stop.by_lap, "reason": stint.next_stop.reason},
                "stops_needed": stint.stops_needed,
                "fuel_stops": None if stint.fuel is None else stint.fuel.stops,
                "tyre_stops": None if stint.tyres is None else stint.tyres.stops,
            },
            # the game's race settings as entered, and where the race stands against them
            "settings": settings.as_dict(),
            "rules": {
                "required": [{"compound": code, "name": names[code],
                              "used": code in fitted_so_far}
                             for code in settings.required_tyres],
                # None while no tyres have been entered, when it cannot be known
                "required_left": None if stint.required_left is None
                else list(stint.required_left),
                "min_pit_stops": settings.min_pit_stops,
                "stops_made": stint.stops_made,
                "min_stops_left": stint.min_stops_left,
            },
            # what a stop still to come is taken to cost
            "stop_model": {
                "base_ms": ms(stop_base),
                "measured": stop_measured,
                "refuel_lps": None if refuel_lps is None else round(refuel_lps, 2),
                "refuel_ms": outlook.refuel_ms,
            },
            "pit_stops": [{"id": p.id, "duration_ms": p.duration_ms, "source": p.source}
                          for p in pit_stops],
            # every stop known of, by the first lap after it. seen in telemetry, or
            # known only because new tyres were entered
            "stops": [
                {"run": run, "lap": lap, "seen": (run, lap) in seen,
                 "box_ms": seen[run, lap].duration_ms if (run, lap) in seen else None,
                 "fuel_added": seen[run, lap].detail.get("fuel_added")
                 if (run, lap) in seen else None,
                 "fuel_seconds": seen[run, lap].detail.get("fuel_seconds")
                 if (run, lap) in seen else None,
                 "tyres_changed": seen[run, lap].detail.get("tyres_changed")
                 if (run, lap) in seen else None,
                 "compound": next((s.compound for s in tyre_sets
                                   if (s.run, s.from_lap) == (run, lap)), None),
                 # from leaving the track to rejoining it, and that against racing the stretch
                 "lane_ms": seen[run, lap].detail.get("lane_ms") if (run, lap) in seen else None,
                 "lane_loss_ms": seen[run, lap].detail.get("lane_loss_ms")
                 if (run, lap) in seen else None,
                 "serviced": not seen[run, lap].detail.get("no_service", False)
                 if (run, lap) in seen else None,
                 # the stop began or happened while nothing was being received: the fuel is
                 # a least figure and tyres not seen to change may still have been changed
                 "partly_seen": bool(seen[run, lap].detail.get("partly_seen"))
                 if (run, lap) in seen else False,
                 "loss_ms": ms(loss)}
                for (run, lap), loss in losses.items()
            ],
            "stop_loss_ms": ms(session.stop_loss_ms()),
            "planned_pit_losses_remaining_ms": list(outlook.pits),
            "pace": {
                "eligible_laps": outlook.pace.eligible_laps,
                "overall_ms": ms(outlook.pace.overall_ms),
                "rolling_ms": ms(outlook.pace.rolling_ms),
                "rolling_laps": outlook.pace.rolling_laps,
                "rolling_window": session.config.rolling_window,
                "last_ms": outlook.pace.last_ms,
                "fastest_ms": outlook.pace.fastest_ms,
                "slowest_ms": outlook.pace.slowest_ms,
            },
            "projection": {
                "pace_source": outlook.choice.source,
                "compound": outlook.compound,
                "pace_on_compound": outlook.pace_on_compound,
                # stops still needed that were taken off at the measured cost
                "stops_included": outlook.stops_included,
                "pace_laps": outlook.choice.laps_used,
                "pace_ms": ms(outlook.choice.pace_ms),
                "lap_progress_known": outlook.prediction is not None,
                "at_pace": prediction_dict(outlook.prediction),
                # in a lap race the laps to go are known, so there is no range
                "fewest": prediction_dict(outlook.fewest or (lap_race and outlook.prediction) or None),
                "most": prediction_dict(outlook.most or (lap_race and outlook.prediction) or None),
                # a lap race only: the projected time to the flag at this pace
                "time_to_flag_ms": outlook.time_to_flag_ms,
            },
            "scenarios": scenarios,
        }


def main() -> None:
    try:
        asyncio.run(Server().run())
    except (KeyboardInterrupt, BrokenPipeError):
        pass


if __name__ == "__main__":
    main()
