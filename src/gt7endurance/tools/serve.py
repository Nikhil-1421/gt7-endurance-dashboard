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
    {"cmd": "new", "ip": ..., ["mode": "race", "practice" or "qualifying"], ["minutes": ...],
     ["laps": ...], ["expected_lap_ms"], ["rolling_window"], ["planned_pit_losses_ms"],
     ["start_now"], ["compound"], ["settings"], ["tyre_life"]}
    {"cmd": "handover", ["minutes": ...], ["laps": ...]}
    {"cmd": "take_as_race"} or {"cmd": "take_as_laps"}
    {"cmd": "name", "as": "practice", "qualifying" or null, ["session_id"]}
    {"cmd": "follow", "ip": ..., ["hint": true]}
    {"cmd": "guide"}
    {"cmd": "history"}
    {"cmd": "review", "session_id": ...}
    {"cmd": "race_length", "laps": ...} or {"cmd": "race_length", "minutes": ...}
    {"cmd": "use_practice"}
    {"cmd": "decline_practice"}
    {"cmd": "setup", "setup": {["tcs"], ["brake_balance"], ["abs"], ["note"]}}
    {"cmd": "note", "text": ...}
    {"cmd": "export", ["to": folder]}
    {"cmd": "resume", "ip": ...}
    {"cmd": "end"}
    {"cmd": "adjust", "delta_ms": ...}
    {"cmd": "mark", "lap_id": ..., ["kind"], ["excluded"], ["off_road_allowed"], ["reason"]}
    {"cmd": "pit", "duration_ms": ...}
    {"cmd": "tyres", "compound": ..., ["from_lap"]}
    {"cmd": "tyres_leave"}
    {"cmd": "tyres_move", "tyre_set_id": ..., "from_lap": ...}
    {"cmd": "tyres_remove", "tyre_set_id": ...}
    {"cmd": "tyre_life", "compound": ..., "laps": ... or null}
    {"cmd": "settings", "settings": {...}, ["tyre_life": {compound: laps or null}]}
    {"cmd": "surface", "surface": "dry" or "wet"}
    {"cmd": "saved"}
    {"cmd": "save_as", "name": ..., ["settings": {...}], ["tyre_life"], ["minutes"], ["laps"]}
    {"cmd": "saved_use", "name": ...}
    {"cmd": "saved_drop", "name": ...}
    {"cmd": "track", "track_id": ...}
    {"cmd": "reference", "lap_id": ... or null}
    {"cmd": "catalog"}
    {"cmd": "trace", "lap_id": ..., ["id"]}
    {"cmd": "corners", "lap_id": ..., ["id"]}
    {"cmd": "compare", "a": lap id, "b": lap id, ["id"]}
    {"cmd": "lap_file", "lap_id": ..., ["from": who it is from], ["id"]}
    {"cmd": "lap_import", "text": a lap file's text, ["name": its file name], ["id"]}
    {"cmd": "discover"}
    {"cmd": "console", "ip": ...}

wherever a command takes "ip" it takes "relay_port" in its place: a port on this
computer to which another program (SimHub, with its udp forwarding) passes on
the telemetry it receives. the game sends to one port only and one program can
hold it; with a relay port the tracker asks the console for nothing and takes
what arrives there.

catalog answers with a "catalog" message listing every track in the car and
track database, for the driver to pick from when the track is not recognised.

trace answers with a "trace" message: every packet of that lap, as columns of
packets since the lap began, position, speed in m/s, engine speed, throttle and
brake (0 to 255) and gear; and, for a lap that has them, fuel, the four tyre
temperatures (tyre_fl, tyre_fr, tyre_rl, tyre_rr) and steering in radians at the
wheel. corners answers with a "corners" message: that lap cut into corners, each
with where it begins, its slowest point, its exit and its end in metres driven
from the lap's first packet, and the speed at the first two. compare answers with a
"comparison" message: lap b set against lap a, as "lap" (rows of what, a, b and
against, for the whole lap) and "pieces" (the run to the first corner, number 0,
then each of lap a's corners with the seconds lap b lost in it and its own
rows). across ({["days": ...]}) answers with an "across" message: what has
been driven in every session, or those of the last so many days, as "totals"
and as "places", one for each track and car with its best lap and the figures
of its laps that count. race_estimate ({"session_id": ..., "minutes": ...} or "laps") answers
with a "race_estimate" message: the laps a race of that length comes to at that
session's average lap, and the fuel they take at its fuel a lap. between states
a "live" message carries the delta to the reference lap whenever it has moved.

discover looks for consoles on the network (telemetry/discover.py) and answers
with a "consoles" message a couple of seconds later. console points the
running session at another address, for when the console's address changed.

a session is a race unless mode says practice or qualifying. practice has no
length; qualifying may have one, in minutes. laps driven with no race on in a race
session are given what both of those show, and name says which of them they were: that
settles what is shown and nothing about what is recorded. handover ends a practice or
qualifying session and starts a race session on the same console with the same
settings, tyre life, track and tyres, so that nothing is typed twice.

a race session whose car and track were practised is offered what practice
found, as "practice_offer" in the state: use_practice takes it as the tyre
life, the fuel a lap and the lap time to expect; decline_practice stops the
offer.

when a race session that is running finds the game back on a grid, the race was
restarted or another began. with no lap recorded the session goes back to
waiting for the start. otherwise it is ended and a new one waits for the start
in its place: with the same settings, tyres and track when the race was begun
again, and with only the race settings when the race had run its course, since
the next may be in another car at another track.

a session set up for races decides at each start what it is following. a race
says its distance, starts from a grid, has its lap clock running before the
line, or has the car rolling from the moment it is put on the road; failing
those, a length that was given means a race. laps that begin out of the pits,
or with none of those, are a warm-up ("warm_up" in the state): recorded in
full with nothing counted down. when a race then forms, the warm-up is ended
and a race session follows, on the very packet it starts on. take_as_race is
for what cannot be told: without a lap clock in the packet, a lobby's rolling
start looks like a car leaving the pits. a session is one car's: another car
with laps recorded ends it and one of the same kind follows. a night of races, with laps in the room
between them, is followed this way with the tracker started once, and one
session hands over to the next between two packets with none lost.

the downloadable app needs none of these to begin (tools/follow.py): it listens to
the console by itself and makes a session when the car is first on the road. until then
a "watching" message each second says what it is waiting for. follow says which
console, or which port with "relay_port"; as a hint it counts only while none is known.

setup is the car's own settings, entered because the game does not report
them. together with the lobby's tyre wear and fuel rates they are what a run
is driven under: each counts from the lap in progress, or from the next run
when the car is in the pits between runs, and practice keeps stints driven
under different ones apart.

note keeps a line from the driver with the session, run and lap it was said
on, in the session's events and in notes.jsonl in the data folder. export
copies the sessions, the recordings and the notes to gt7-test-data in the
Downloads folder, which is how they are handed over for looking at. neither
needs a session.

settings are the game's race settings, as tracking/settings.py lists them. the weather
among them makes the track dry or wet, and surface says so outright when the track is
not what the weather entered makes it: either counts from the lap in progress, and
laps in the wet are kept apart from laps in the dry. "weather" in the state says what
is in force and what the layout offers.

save_as keeps a race's settings under a name: those given, or with none given those
of the session attached, with its tyre life, length, track and car. saved lists them
in a "saved" message, as does any change to them. saved_use gives the session attached
the settings kept under a name, and their race length where the session has none;
saved_drop forgets them. none of this needs a session but saved_use.
    {"cmd": "calc", "id": ..., ["pace_ms"], ["laps"], ["pit_losses_ms"]}
"""

import asyncio
import base64
import dataclasses
import ipaddress
import json
import shutil
import sqlite3
import sys
import time
from fractions import Fraction
from importlib.resources import files
from pathlib import Path

from gt7endurance import __build__, __version__
from gt7endurance.power import KeepAwake
from gt7endurance.calc import pace as pace_calc
from gt7endurance.calc.prediction import (
    Prediction, RaceState, predict, predict_laps, required_pace_ms,
)
from gt7endurance.tools.follow import Follower
from gt7endurance.storage.store import MODES, PRACTICE, QUALIFYING, RACE, SessionConfig, Store
from gt7endurance.telemetry import TelemetryPipeline, TelemetryReceiver, asked_for, data_age_ns
from gt7endurance.telemetry.protocol import KINDS_BY_SIZE
from gt7endurance.telemetry import discover
from gt7endurance.telemetry.capture import CaptureWriter
from gt7endurance.tracking.clock import RUNNING, wall_clock_ms
from gt7endurance.tracking.trace import FIRST as TRACE_FIRST
from gt7endurance import catalog
from gt7endurance.tracking import against, cartest, corners, findings, lapfile, offroad, practice, refill, review
from gt7endurance.tracking import testing
from gt7endurance.tracking import tyres as tyre_rules
from gt7endurance.tracking.session import (
    ANOTHER_CAR, ANOTHER_TRACK, CAR_CHANGED, RACE_OVER, STANDING, WARM_UP_OVER,
    SessionTracker, lap_in_progress,
)
from gt7endurance.tracking import weather as weather_rules
from gt7endurance.tracking.settings import (
    LOBBY_CONDITIONS, SURFACE, describe, parse as parse_settings,
)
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


def plural_laps(count: int) -> str:
    return f"{count} lap{'' if count == 1 else 's'}"


PHOTO_LIMIT = 600_000


def wear_dict(kept) -> dict:
    """a reading of the tyres after a stint, with what it comes to a lap."""
    found = cartest.wear(kept.left, kept.laps)
    return {"left": kept.left, "laps": kept.laps, "worst": found.worst,
            "rate": round(float(found.rate), 2), "life": found.life, "photo": kept.has_photo,
            "marks": kept.marks}


def findings_dict(found, entered: dict, worn=()) -> dict:
    """what practice found, for the dashboard. entered is the tyre life the driver has set;
    worn is the readings of the tyres kept for the session's stints."""
    worn = {(kept.run, kept.from_lap): wear_dict(kept) for kept in worn}
    def percent(share):
        return None if share is None else round(float(share) * 100, 2)

    def litres(value):
        return None if value is None else round(value, 3)
    return {
        "laps": found.laps,
        "fuel_per_lap": litres(found.fuel_per_lap),
        "stints": [
            {"run": s.run, "from_lap": s.from_lap, "compound": s.compound, "current": s.current,
             "laps": s.laps, "counted": s.counted, "best_ms": s.best_ms,
             "average_ms": ms(s.average_ms), "fading_since": s.fading_since,
             "fading_by": s.fading_by, "drop_percent": percent(s.drop),
             "fuel_per_lap": litres(s.fuel_per_lap),
             # what it was driven under, in a few words, and the laps on which that changed
             "conditions": describe(s.conditions), "changed_on": list(s.changed_on),
             # what was left of the tyres after it, where they were photographed or typed in
             "wear": worn.get((s.run, s.from_lap))}
            for s in found.stints],
        # what the car and the lobby are set to now, as entered
        "conditions": found.conditions, "conditions_text": describe(found.conditions),
        "compounds": [
            {"compound": c.compound, "name": tyre_rules.COMPOUNDS[c.compound], "stints": c.stints,
             "laps": c.laps, "longest": c.longest, "best_ms": c.best_ms, "pace_ms": c.pace_ms,
             "useful": list(c.useful),
             "suggested": None if c.suggested is None else {
                 "laps": c.suggested[0], "why": c.suggested[1]},
             # what the driver has decided, which is what counts
             "entered": entered.get(c.compound),
             "fuel_per_lap": litres(c.fuel_per_lap),
             # a compound has a row for each set of conditions it was driven under; only
             # the row under those in force now speaks for the tyres as they are
             "conditions": describe(c.conditions), "current": c.current}
            for c in found.compounds],
    }
PHONE_COMMANDS = ("tyres", "tyres_leave", "tyres_move", "tyres_remove", "tyre_wear")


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


def checked_port(port) -> int:
    try:
        number = int(str(port).strip())
    except ValueError:
        number = 0
    if not 1024 <= number <= 65535:
        raise ValueError(f"the port must be a number from 1024 to 65535, not {str(port)!r}")
    return number


def source_of(c: dict) -> dict:
    """where a command says the telemetry is to come from: the console at "ip", or, with
    "relay_port", another program on this computer that receives it and passes it on."""
    if c.get("relay_port") not in (None, ""):
        return {"relay_port": checked_port(c["relay_port"])}
    return {"ip": checked_address(c.get("ip"))}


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

    def __init__(self, folder: Path | None = None, send=emit, mono_ns=time.monotonic_ns,
                 wall_ms=wall_clock_ms, by_itself: bool = False):
        self.database = DATABASE if folder is None else folder / DATABASE
        self.captures = CAPTURES if folder is None else folder / CAPTURES
        self.emit = send
        # the clocks every session is given; tests hand in their own
        self.mono_ns, self.wall_ms = mono_ns, wall_ms
        self.database.parent.mkdir(parents=True, exist_ok=True)
        self.store = Store(self.database, wall_ms=wall_ms)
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
        # set in place of the console's address when another program passes the telemetry on
        self.relay_port: int | None = None
        self.searching: asyncio.Task | None = None
        # what practice has to offer the race session attached, by that session's car and track
        self.offer: tuple | None = None
        self.awake = KeepAwake()
        # one at a time takes the port and says which session the packets are for
        self.taking = asyncio.Lock()
        # finds the console and makes sessions with nothing pressed; None when driven by
        # commands alone
        self.follower = Follower(self, self.database.parent / "console.json") if by_itself else None
        # a newer release of the app than this one, once the app has learned of one
        self.update: dict | None = None

    # lifecycle

    def newer_release(self, newer: dict | None) -> None:
        """a newer release of the app is out: pages open now are told, and later ones in
        their hello."""
        self.update = newer
        self.emit({"type": "update", "update": newer})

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
            "build": __build__,
            "catalog": catalog.revision(),
            # a newer release of the app, when the daily question found one (updates.py)
            "update": self.update,
            "share_port": self.share.port,
            # where the telemetry is being taken from, when a session is being followed
            "listening": self.listening_to(),
            # sessions begin by themselves here: the page has nothing to start
            "by_itself": self.follower is not None,
            # race settings kept under a name, to be picked on the start form or in a session
            "saved": self.saved()["saved"],
            "running_session": None if running is None else {
                "id": running.id, "car": running.config.car or None,
                "track": running.config.track or None, "duration_ms": running.config.duration_ms,
                "mode": running.config.mode,
                "laps": len(self.store.laps(running.id)),
            },
        }

    async def start(self) -> None:
        await self.share.start()
        self.ticker = asyncio.create_task(self.tick())
        self.pulser = asyncio.create_task(self.pulse())
        self.filler = asyncio.create_task(self.fill_in())
        self.following = asyncio.create_task(self.follower.run()) if self.follower else None

    async def fill_in(self) -> None:
        """what laps kept by an earlier version lack and their recordings hold."""
        await self.fill_in_traces()
        await self.read_off_road()

    async def read_off_road(self) -> int:
        """laps recorded before the time off the road was kept are given it, once for each
        recording, off to one side like the traces."""
        found_off = 0
        try:
            found = refill.recordings(self.captures)
            gone_through = refill.done(self.captures, refill.DONE_OFF_ROAD)
            for session_id, path in found:
                size = path.stat().st_size
                if gone_through.get(path.name) == size \
                        or (self.capture is not None and path == self.capture.path):
                    continue
                later = [other for other, _ in found if other > session_id]
                wanted = self.store.laps_not_told(session_id, later[0] if later else None)
                if wanted:
                    told = await asyncio.to_thread(offroad.from_recording, path, wanted)
                    found_off += self.store.tell_off_road(told, path.name)
                gone_through[path.name] = size
                refill.note_done(self.captures, gone_through, refill.DONE_OFF_ROAD)
        except (OSError, ValueError, KeyError, sqlite3.Error) as error:
            print(f"old laps were not looked at for leaving the road: {error}", file=sys.stderr)
        return found_off

    async def fill_in_traces(self) -> int:
        """laps kept before a trace held fuel, tyre temperatures and steering are given them
        from the recording made beside their session, once for each recording. the reading is
        done off to one side, so a session being followed is not held up by it."""
        filled = 0
        try:
            found = refill.recordings(self.captures)
            gone_through = refill.done(self.captures)
            for session_id, path in found:
                size = path.stat().st_size
                if gone_through.get(path.name) == size \
                        or (self.capture is not None and path == self.capture.path):
                    continue
                # a recording runs on through the sessions that followed without a new one
                later = [other for other, _ in found if other > session_id]
                wanted = self.store.first_traces(session_id, later[0] if later else None)
                if wanted:
                    packed = await asyncio.to_thread(
                        lambda: {lap_id: trace.encode()
                                 for lap_id, trace in refill.from_recording(path, wanted)})
                    filled += self.store.add_to_traces(packed, path.name)
                gone_through[path.name] = size
                refill.note_done(self.captures, gone_through)
        except (OSError, ValueError, sqlite3.Error) as error:
            print(f"old laps were not given their later columns: {error}", file=sys.stderr)
        return filled

    async def close(self) -> None:
        self.ticker.cancel()
        self.pulser.cancel()
        self.filler.cancel()
        if self.following is not None:
            self.following.cancel()
        left = self.session, self.capture
        await self.detach()
        self.leave(*left)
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
        sent = (None, None)
        while True:
            await asyncio.sleep(LIVE_INTERVAL_S)
            behind = beside = None
            if self.session is not None and self.receiver is not None:
                # each on its own: one failing does not take the other with it
                try:
                    behind = self.session.behind_ms()
                except Exception:
                    behind = None
                try:
                    beside = self.session.beside()
                except Exception:
                    beside = None
            if (behind, beside) != sent:
                sent = (behind, beside)
                # beside: the lap to beat at the place the car is (tracking/beside.py)
                self.emit({"type": "live", "behind_ms": behind, "beside": beside})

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
            elif self.follower is not None:
                self.emit(self.follower.watching())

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

    async def attach(self, session: SessionTracker, ip: str | None = None,
                     relay_port: int | None = None) -> None:
        # refused here, before the receiver, so a mistyped address is an error and not a silence
        if relay_port is None:
            ip = checked_address(ip)
        else:
            ip, relay_port = None, checked_port(relay_port)
        async with self.taking:
            self.packets_noted = None
            # the new capture file is opened first: if it cannot be, what is attached now stays
            capture = CaptureWriter(self.new_capture(session.session_id))
            left = self.session, self.capture
            await self.detach()
            if left[0] is not None and left[0].session_id != session.session_id:
                self.leave(*left)
            self.capture = capture
            self.switch(session)
            self.listen_to(ip, relay_port)
        if self.follower is not None:
            self.follower.on_road()
            self.follower.remember(ip=ip, relay_port=relay_port)
        self.stay_awake()

    async def listen(self, ip: str | None = None, relay_port: int | None = None) -> None:
        """take in the telemetry with no session yet: the follower makes one when there is
        something to record."""
        async with self.taking:
            if self.session is None:
                await self.detach()
                self.listen_to(ip, relay_port)
        self.dirty.set()

    def new_capture(self, session_id: int) -> Path:
        return capture_path(session_id, self.captures)

    def leave(self, session: SessionTracker | None, capture: CaptureWriter | None) -> None:
        """a session is no longer followed: one that came to nothing is not kept."""
        if session is not None and self.follower is not None:
            self.follower.leave(session.session_id, None if capture is None else capture.path)

    def listen_to(self, ip: str | None, relay_port: int | None) -> None:
        self.console_ip, self.relay_port = ip, relay_port
        # with no console's address to go by, any address on the home network finds this
        # computer's own
        address = lan_address(ip or "10.255.255.255")
        self.share_url = f"http://{address}:{self.share.port}" if address and self.share.port else None
        # packets go to whichever session is being followed when they arrive, so that one
        # session can hand over to the next between two packets with none lost
        listen = {} if relay_port is None else {"relayed": True, "telemetry_port": relay_port}
        self.receiver = TelemetryReceiver(ip or "", TelemetryPipeline(on_sample=self.on_sample),
                                          on_datagram=self.record, **asked_for(), **listen)
        self.receiver_task = asyncio.create_task(self.receiver.run())

    def record(self, data: bytes, received_ns: int) -> None:
        if self.capture is not None:
            self.capture.write(data, received_ns)
        elif self.follower is not None:
            self.follower.recent.append((data, received_ns))

    def stay_awake(self) -> None:
        if self.awake.how is None and self.awake.hold() is None:
            self.emit({"type": "notice", "message": "this computer could not be kept awake from "
                       "here: set it not to sleep while the race is on"})

    def switch(self, session: SessionTracker) -> None:
        """follow this session from the next packet on. the recording carries on in the same
        file: it is the console's stream, whichever session a packet falls to."""
        self.session = session
        session.on_change = lambda text: (self.emit({"type": "notice", "message": text}),
                                          self.dirty.set())
        session.on_lap = lambda lap: self.dirty.set()
        session.on_new_grid = self.new_grid
        session.on_race_start = self.race_start
        self.offer = None
        self.packets_noted = None
        self.dirty.set()

    def on_sample(self, sample) -> None:
        if self.session is None:
            if self.follower is not None:
                self.follower.on_sample(sample)
            return
        if self.follower is not None and sample.packet.car_on_track:
            self.follower.on_road()
        self.session.on_sample(sample)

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
        source = source_of(c)
        # a race is timed, or a set number of laps. given neither, a lap race still gets its
        # length from the game; a timed one is recorded without a projection
        mode = c.get("mode") or RACE
        if mode not in MODES:
            raise ValueError(f"a session is one of {', '.join(MODES)}")
        minutes = float(c.get("minutes") or 0)
        config = SessionConfig(
            # practice runs for as long as the driver likes; qualifying may have a time limit
            duration_ms=round(minutes * 60_000) if minutes and mode != PRACTICE else None,
            race_laps=int(c["laps"]) if c.get("laps") and mode == RACE else None,
            expected_lap_ms=c.get("expected_lap_ms"),
            rolling_window=int(c.get("rolling_window", 5)),
            planned_pit_losses_ms=tuple(c.get("planned_pit_losses_ms", ())),
            mode=mode,
        )
        if c.get("compound") and c["compound"] not in tyre_rules.COMPOUNDS:
            raise ValueError(f"compound must be one of {', '.join(tyre_rules.COMPOUNDS)}")
        # refused before anything is created, so a bad setting does not leave a session behind
        settings = parse_settings(c.get("settings"))
        tyre_life = self.checked_tyre_life(c.get("tyre_life"))
        session = self.create(config, settings.as_dict(), tyre_life, c.get("compound"))
        if c.get("start_now"):
            session.start()
        await self.attach(session, **source)

    def resumed(self, session_id: int) -> SessionTracker:
        return SessionTracker.resume(self.store, session_id, self.mono_ns, self.wall_ms)

    def create(self, config: SessionConfig, settings: dict, tyre_life: dict,
               compound: str | None) -> SessionTracker:
        session = SessionTracker.create(self.store, config, self.mono_ns, self.wall_ms)
        session.set_settings(settings)
        for code, laps in tyre_life.items():
            if laps is not None:
                session.set_tyre_life(code, laps)
        if compound:
            session.set_tyres(compound, 1)
        return session

    def successor(self, old: SessionTracker, config: SessionConfig, why: str) -> SessionTracker:
        """a session that takes over from another on the same console: same settings, tyre
        life and track, on the tyres the other ended on."""
        stored = self.store.session(old.session_id)
        sets = self.store.tyre_sets(old.session_id)
        on_now = tyre_rules.fitted(sets, *lap_in_progress(self.store, old.session_id))
        if config.mode == RACE and old.config.mode == RACE:
            # a race begun again starts on what it started on
            on_now = tyre_rules.fitted(sets, 1, 1)
        if why in (RACE_OVER, WARM_UP_OVER, ANOTHER_CAR, CAR_CHANGED, ANOTHER_TRACK):
            # another race, quite possibly in another car at another track: nothing about
            # the tyres is taken for granted
            on_now = None
        session = self.create(config, stored.race_settings, stored.tyre_life,
                              None if on_now is None else on_now.compound)
        if old.track_id is not None and why not in (RACE_OVER, ANOTHER_TRACK):
            # the laps before were driven where what follows them will be, as a rule: the
            # room a warm-up was in is the room its race is in. the first lap checks it
            session.carry_track(old.track_id, old.session_id)
        if why not in (RACE_OVER, ANOTHER_TRACK):
            session.knows_the_road_of(old)
        # after practice or qualifying the race waits for its start, however the car is lapping
        session.follow(old.session_id, why)
        # what was decided about practice's figures is not asked again
        for answer in ("practice_used", "practice_declined"):
            given = self.store.last_event(old.session_id, answer)
            if given is not None and config.mode == RACE and old.config.mode == RACE \
                    and why not in (RACE_OVER, WARM_UP_OVER, ANOTHER_CAR, CAR_CHANGED,
                                    ANOTHER_TRACK):
                self.store.log_event(session.session_id, answer, given.payload)
        return session

    def new_grid(self, old: SessionTracker, sample) -> None:
        """the tracker saw something that is not this session's: a race back on a grid, a
        warm-up whose race is forming, or another car. the session that follows takes this
        same packet."""
        try:
            if old is not self.session:
                return
            recorded = len(self.store.laps(old.session_id))
            # a timed race has no distance to go by: there it is where the car was put down
            forming = sample.packet.total_laps > 0 or old.on_grid
            another = old.car_code is not None and 0 < sample.packet.car_code != old.car_code
            if not recorded:
                # nothing to keep: the same session waits for whatever starts next
                self.store.withdraw_start(
                    old.session_id, {"why": "back at the start with no lap done"},
                    old.clock.real_elapsed_ms())
                waiting = self.resumed(old.session_id)
                # what the car has done since the game put it down is the next start's story
                waiting.take_over(old.start_seen())
                self.switch(waiting)
                self.emit({"type": "notice", "message":
                           "a race is forming before a lap of the warm-up was done: waiting "
                           "for its start" if old.warm_up and forming else
                           "out again in another car before a lap was done: waiting for lap 1"
                           if another else
                           "back in the pits before a lap was done: waiting for lap 1"
                           if old.warm_up else
                           "back on the grid before a lap was done: waiting for the start again"})
            else:
                why = ANOTHER_TRACK if old.another_track \
                    else (WARM_UP_OVER if forming else ANOTHER_CAR) if old.warm_up \
                    else RACE_OVER if old.config.mode == RACE and self.outlook().finished \
                    else CAR_CHANGED if another else "race restarted"
                new = self.follow_on(old, why)
                if old.on_grid:
                    new.take_over(old.start_seen())
                self.emit({"type": "notice", "message": {
                    WARM_UP_OVER: f"a race is forming: the warm-up, session {old.session_id}, "
                                  f"ended with {plural_laps(recorded)}, and session "
                                  f"{new.session_id} is waiting for the start",
                    ANOTHER_CAR: f"out in another car: the warm-up in the last one, session "
                                 f"{old.session_id}, ended with {plural_laps(recorded)}, and "
                                 f"session {new.session_id} takes the laps in this one",
                    RACE_OVER: f"race over: session {old.session_id} ended with "
                               f"{plural_laps(recorded)}, and session {new.session_id} is "
                               f"waiting for whatever comes next",
                    ANOTHER_TRACK: f"the room has moved to another track: session "
                                   f"{old.session_id} ended with {plural_laps(recorded)}, and "
                                   f"session {new.session_id} takes the laps here",
                    CAR_CHANGED: f"out in another car: session {old.session_id}, in the last "
                                 f"one, ended with {plural_laps(recorded)}, and session "
                                 f"{new.session_id} takes what is driven in this one",
                }.get(why, f"the game is back on a grid: session {old.session_id} ended with "
                           f"{plural_laps(recorded)}, and session {new.session_id} is waiting "
                           f"for the start with the same settings")})
            self.session.on_sample(sample)
        except Exception as error:
            self.carry_on(old, error)

    def race_start(self, old: SessionTracker, sample) -> None:
        """a warm-up's next lap 1 began as a race does: a race, starting on this packet."""
        try:
            if old is not self.session:
                return
            recorded = len(self.store.laps(old.session_id))
            seen = old.start_seen()
            how = " from the grid" if old.start_kind_now(sample.packet) == STANDING else ""
            if not recorded:
                self.store.withdraw_start(
                    old.session_id, {"why": "a race started with no lap of the warm-up done"},
                    old.clock.real_elapsed_ms())
                new = self.resumed(old.session_id)
                self.switch(new)
                self.emit({"type": "notice", "message": f"a race has started{how}"})
            else:
                new = self.follow_on(old, WARM_UP_OVER)
                self.emit({"type": "notice", "message": f"a race has started{how}: "
                           f"the warm-up, session {old.session_id}, ended with "
                           f"{plural_laps(recorded)}, and session {new.session_id} is the race"})
            new.expect_start(seen)
            new.on_sample(sample)
        except Exception as error:
            self.carry_on(old, error)

    def follow_on(self, old: SessionTracker, why: str) -> SessionTracker:
        """end a session and follow a new one of its kind in its place: a race after a race
        or a warm-up, practice after practice in another car."""
        restarted = why == "race restarted"
        # a lap count the game gave is the game's to give again; one that was typed stands
        length = self.store.last_event(old.session_id, "race_length_set")
        typed_laps = None if length is not None and length.payload.get("by") == "game" \
            else old.config.race_laps
        # what was expected of the last race's laps and fuel is carried only into the same
        # race begun again: the next may be in another car
        config = SessionConfig(
            duration_ms=old.config.duration_ms, race_laps=typed_laps,
            expected_lap_ms=old.config.expected_lap_ms if restarted else None,
            rolling_window=old.config.rolling_window,
            planned_pit_losses_ms=old.config.planned_pit_losses_ms,
            expected_fuel_per_lap=old.config.expected_fuel_per_lap if restarted else None,
            mode=old.config.mode)
        # the new session exists before the old one is ended: if it cannot be made, the old
        # one is still running and carries on
        new = self.successor(old, config, why)
        old.end()
        self.emit(self.state())
        self.switch(new)
        return new

    def carry_on(self, old: SessionTracker, error: Exception) -> None:
        """what follows could not be set up. the session carries on as it would have before
        any of this, its next laps another run: better that than a tracker taking in nothing."""
        if old.clock.status == RUNNING:
            old.on_new_grid = old.on_race_start = None
            old.superseded = False
            self.switch(old)
            old.on_new_grid = old.on_race_start = None
        self.emit({"type": "error", "cmd": "new_grid", "id": None,
                   "message": f"could not follow the next start: {error!r}"})

    async def cmd_handover(self, c: dict) -> None:
        """practice or qualifying is over and the race is next, on the same console."""
        old = self.require_session()
        if old.config.mode == RACE:
            raise ValueError("this is already a race session")
        minutes = float(c.get("minutes") or 0)
        config = SessionConfig(
            duration_ms=round(minutes * 60_000) if minutes else None,
            race_laps=int(c["laps"]) if c.get("laps") else None,
            expected_lap_ms=c.get("expected_lap_ms"),
            rolling_window=old.config.rolling_window)
        ip = self.console_ip
        if old.clock.status == RUNNING:
            old.end()
        self.emit(self.state())
        new = self.successor(old, config, old.config.mode)
        self.switch(new)
        self.emit({"type": "notice", "message": f"{old.config.mode} session {old.session_id} "
                   f"ended; race session {new.session_id} is waiting for the start"})

    # what practice found, for a race

    def practice_offer(self, session: SessionTracker) -> dict | None:
        """the newest practice session in this car at this track, as starting figures."""
        if session.config.mode != RACE or session.car_code is None or session.track_id is None:
            return None
        key = (session.session_id, session.car_code, session.track_id)
        if self.offer is not None and self.offer[0] == key:
            return self.offer[1]
        offer = None
        answered = self.store.last_event(session.session_id, "practice_used") \
            or self.store.last_event(session.session_id, "practice_declined")
        if answered is None:
            on_now = tyre_rules.fitted(self.store.tyre_sets(session.session_id),
                                       *lap_in_progress(self.store, session.session_id))
            for stored in self.store.sessions():
                if (stored.car_code, stored.track_id) != key[1:]:
                    continue
                laps = review.is_warm_up(self.store, stored)
                if stored.config.mode != PRACTICE and not laps:
                    continue
                found = practice.findings(SessionTracker.view(self.store, stored.id))
                # the race's own wear and fuel rates, where entered, pick the stints that count
                rates = session.settings.as_dict()
                figures = practice.starting_figures(
                    found, None if on_now is None else on_now.compound,
                    {**{key: rates.get(key) for key in LOBBY_CONDITIONS},
                     SURFACE: session.conditions_now().get(SURFACE)})
                # a few laps before a race are not practice, unless they were called that or
                # were enough to say how long a set lasts
                if laps and not figures["tyre_life"] \
                        and review.named(self.store, stored.id) != PRACTICE:
                    continue
                if figures["tyre_life"] or figures["expected_lap_ms"] or figures["fuel_per_lap"]:
                    offer = {"session": stored.id, "created_wall_ms": stored.created_wall_ms,
                             "laps": found.laps, **figures}
                    break
        self.offer = (key, offer)
        return offer

    async def cmd_use_practice(self, c: dict) -> None:
        session = self.require_session()
        offer = self.practice_offer(session)
        if offer is None:
            raise ValueError("there is no practice session in this car at this track to use")
        for code, laps in offer["tyre_life"].items():
            session.set_tyre_life(code, laps)
        session.set_expected(offer["expected_lap_ms"] or session.config.expected_lap_ms,
                             offer["fuel_per_lap"], {"from_session": offer["session"]})
        self.store.log_event(session.session_id, "practice_used", {"session": offer["session"]},
                             session.clock.real_elapsed_ms())
        self.offer = None

    async def cmd_decline_practice(self, c: dict) -> None:
        session = self.require_session()
        self.store.log_event(session.session_id, "practice_declined", {},
                             session.clock.real_elapsed_ms())
        self.offer = None

    def listening_to(self) -> dict | None:
        if self.receiver is None:
            return None
        return {"ip": self.console_ip} if self.relay_port is None else {"relay_port": self.relay_port}

    async def cmd_resume(self, c: dict) -> None:
        running = self.store.running_session()
        source = source_of(c)
        following = self.session is not None and self.receiver is not None
        if following and source == self.listening_to() \
                and (running is None or running.id == self.session.session_id):
            # already being followed from there: a dashboard that was reopened
            return
        if running is None:
            raise ValueError("no session is running")
        await self.attach(self.resumed(running.id), **source)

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
        source = source_of(c)
        if source == self.listening_to():
            return
        # the same path as reopening the app mid-race: what is stored carries the session over
        await self.attach(self.resumed(session.session_id), **source)
        self.emit({"type": "notice", "message": f"now listening to the console at {source['ip']}"
                   if "ip" in source else "now listening on port "
                   f"{source['relay_port']} for telemetry passed on by another program"})

    async def cmd_end(self, c: dict) -> None:
        self.require_session()
        await self.finish()
        if self.follower is not None:
            # the car may still be out: the next session is the next time out
            self.follower.held = True

    async def finish(self, at_wall_ms: int | None = None) -> None:
        """end the session, now or as of a moment gone by, and stop listening."""
        session = self.session
        if session.clock.status == RUNNING:
            session.end(at_wall_ms)
        self.emit(self.state())
        capture = self.capture
        async with self.taking:
            await self.detach()
            self.session = None
            self.last_state = None
        self.leave(session, capture)
        self.awake.release()
        self.emit({"type": "notice", "message": "session ended"})

    async def cmd_follow(self, c: dict) -> None:
        """listen to this console, or port, from now on."""
        if self.follower is None:
            raise ValueError("this tracker is told what to follow: send new or resume")
        source = source_of(c)
        if c.get("hint") and self.follower.source is not None:
            return
        if self.session is not None:
            await self.cmd_console(c)
        else:
            await self.follower.take(**source)

    async def cmd_name(self, c: dict) -> None:
        """what the driver calls laps with no race on: practice, qualifying, or null for laps."""
        session_id = int(c["session_id"]) if c.get("session_id") is not None \
            else self.require_session().session_id
        if c.get("as") not in (None, PRACTICE, QUALIFYING):
            raise ValueError(f"laps are called {PRACTICE} or {QUALIFYING}, or nothing")
        if not review.is_warm_up(self.store, self.store.session(session_id)):
            raise ValueError("only laps with no race on are given a name")
        self.store.log_event(session_id, "named", {"as": c.get("as")})
        self.emit({"type": "marked", "lap_id": None, "session_id": session_id})

    async def cmd_adjust(self, c: dict) -> None:
        self.require_session().adjust_clock(int(c["delta_ms"]))

    async def cmd_mark(self, c: dict) -> None:
        """what a lap counts as. any lap of any session, followed or not."""
        lap_id = int(c["lap_id"])
        found = self.store.lap(lap_id)
        if found is None:
            raise ValueError(f"there is no lap {lap_id}")
        reason = str(c.get("reason", "marked in the dashboard"))
        if "kind" in c:
            if c["kind"] not in LAP_KINDS:
                raise ValueError(f"kind must be one of {', '.join(LAP_KINDS)}")
            self.store.set_lap_kind(lap_id, c["kind"], reason)
        if "excluded" in c:
            self.store.set_lap_excluded(lap_id, bool(c["excluded"]), reason)
        if "off_road_allowed" in c:
            if not found[0].off_road_ms:
                raise ValueError(f"lap {found[0].lap_number} was not seen to leave the road")
            self.store.allow_off_road(lap_id, bool(c["off_road_allowed"]), reason)
        if self.session is not None and self.session.clock.status == RUNNING:
            # the lap to beat may have been this one
            self.session.laps_marked()
        self.emit({"type": "marked", "lap_id": lap_id, "session_id": found[1]})

    async def cmd_trace(self, c: dict) -> None:
        """one lap's trace, every packet of it, for comparing laps and for export. any lap
        of any session; "columns" asks for some of them only."""
        lap_id = int(c["lap_id"])
        found = self.store.lap(lap_id)
        if found is None:
            raise ValueError(f"there is no lap {lap_id}")
        lap, session_id = found
        trace = self.store.lap_trace(lap_id)
        if trace is None:
            raise ValueError(f"lap {lap.lap_number} was not seen from its start, so it has no trace")
        every = {name: getattr(trace, name) for name in TRACE_FIRST}
        # the later columns, for the laps that have them: a lap kept before 2026-12-05 whose
        # recording is gone has none, and steering needs the long packet
        every.update({"fuel": trace.fuel, "steering": trace.steering},
                     **{f"tyre_{wheel}": column for wheel, column
                        in zip(("fl", "fr", "rl", "rr"), trace.tyres or (None,) * 4)})
        wanted = [name for name in every if name in c["columns"]] if c.get("columns") else every
        self.emit({"type": "trace", "id": c.get("id"), "lap_id": lap_id, "session": session_id,
                   "run": lap.run, "lap": lap.lap_number, "duration_ms": lap.duration_ms,
                   "ticks": lap.ticks, "missed": trace.missed,
                   "columns": {name: list(every[name]) for name in wanted if every[name] is not None}})

    async def cmd_corners(self, c: dict) -> None:
        """one lap cut into corners (tracking/corners.py), each place in metres driven from
        the lap's first packet: the same count the page makes along a trace."""
        lap_id = int(c["lap_id"])
        trace = self.store.lap_trace(lap_id) if self.store.lap(lap_id) is not None else None
        if trace is None:
            raise ValueError(f"there is no lap {lap_id} with a trace to cut into corners")
        metres = corners.distances(trace)
        self.emit({"type": "corners", "id": c.get("id"), "lap_id": lap_id, "length_m": metres[-1],
                   "corners": [{"number": one.number, "begins_m": metres[one.begins],
                                "slowest_m": metres[one.slowest], "exit_m": metres[one.exit],
                                "ends_m": metres[one.ends],
                                "begins_kmh": trace.speed[one.begins] * 3.6,
                                "slowest_kmh": trace.speed[one.slowest] * 3.6}
                               for one in corners.corners(trace)]})

    async def cmd_compare(self, c: dict) -> None:
        """lap b set against lap a (tracking/findings.py): lap a's corners, the seconds lap b
        lost in each, and both laps' figures side by side for each corner and for the lap.
        worked out off to one side, so a session being followed is not held up."""
        ids = int(c["a"]), int(c["b"])
        laps = []
        for lap_id in ids:
            found = self.store.lap(lap_id)
            trace = None if found is None else self.store.lap_trace(lap_id)
            if trace is None:
                raise ValueError(f"there is no lap {lap_id} with a trace to compare")
            lap, session_id = found
            # each lap on its own clock: its packets share out the time the game gave it
            tick_s = lap.duration_ms / 1000 / lap.ticks if lap.duration_ms and lap.ticks else 1 / 60
            # what it was driven with, for the two to be seen to be like for like or not
            on = tyre_rules.fitted(self.store.tyre_sets(session_id), lap.run, lap.lap_number)
            about = {"car": self.store.session(session_id).config.car or None,
                     "compound": None if on is None else tyre_rules.COMPOUNDS.get(on.compound, on.compound),
                     "tyre_laps": None if on is None else lap.lap_number - on.from_lap + 1}
            laps.append((trace, tick_s, lap.duration_ms, about))

        def work():
            (one, one_tick, one_ms, one_about), (two, two_tick, two_ms, two_about) = laps
            a = against.Along.own(one, one_tick)
            b = against.Along(two, against.place(one, two, a.metres), two_tick)
            return findings.compare(a, b, corners.corners(one), one_ms, two_ms, (one_about, two_about))

        self.emit({"type": "comparison", "id": c.get("id"), "a": ids[0], "b": ids[1],
                   **await asyncio.to_thread(work)})

    async def cmd_lap_file(self, c: dict) -> None:
        """one lap as a file to hand on (tracking/lapfile.py): answered with its name and its
        text. "from" is who to say the lap is from."""
        lap_id = int(c["lap_id"])
        found = self.store.lap(lap_id)
        trace = None if found is None else self.store.lap_trace(lap_id)
        if trace is None or not found[0].ticks or found[0].duration_ms is None:
            raise ValueError(f"there is no lap {lap_id} timed and kept whole to make a file of")
        lap, session_id = found
        session = self.store.session(session_id)
        on = tyre_rules.fitted(self.store.tyre_sets(session_id), lap.run, lap.lap_number)
        text = lapfile.write(
            lap.duration_ms, lap.ticks, lap.lap_number, trace, car=session.config.car,
            car_code=session.car_code, track=session.config.track, track_id=session.track_id,
            compound=None if on is None else on.compound, driver=str(c.get("from") or "")[:120],
            written_by=f"Sekka {__version__} {__build__}".strip(),
            recorded_wall_ms=lap.recorded_wall_ms)
        self.emit({"type": "lap_file", "id": c.get("id"), "lap_id": lap_id, "text": text,
                   "name": lapfile.file_name(session.config.track, session.config.car, lap.duration_ms)})

    async def cmd_lap_import(self, c: dict) -> None:
        """a lap file's text, brought in: checked, then kept in a session of its own. a lap
        already here is not kept twice."""
        lap = lapfile.read(str(c.get("text") or ""))
        if lap.compound not in tyre_rules.COMPOUNDS:
            lap = dataclasses.replace(lap, compound=None)
        session_id, lap_id, new = self.store.import_lap(lap, str(c.get("name") or "")[:120])
        self.emit({"type": "lap_imported", "id": c.get("id"), "session": session_id, "lap_id": lap_id,
                   "new": new, "duration_ms": lap.duration_ms, "car": lap.car or None,
                   "track": lap.track or None, "from": lap.driver or None})

    async def cmd_guide(self, c: dict) -> None:
        """the user guide, and the walkthroughs with the recorded race they are given on."""
        web = files("gt7endurance.web")
        self.emit({"type": "guide", "id": c.get("id"),
                   "text": web.joinpath("guide.md").read_text(encoding="utf-8"),
                   "walkthroughs": json.loads(web.joinpath("walkthroughs.json").read_text(encoding="utf-8")),
                   "moments": json.loads(web.joinpath("walkthrough_states.json").read_text(encoding="utf-8"))})

    async def cmd_history(self, c: dict) -> None:
        """the sessions there are to look back at, the newest first."""
        self.emit({"type": "history", "id": c.get("id"), "sessions": review.history(self.store)})

    async def cmd_review(self, c: dict) -> None:
        """one session's laps and sectors, and the laps from other sessions to set them
        against. it need not be the session being followed."""
        self.emit({"type": "review", "id": c.get("id"),
                   **review.session(self.store, int(c["session_id"]))})

    async def cmd_across(self, c: dict) -> None:
        """what has been driven over every session, or over the last so many days."""
        days = c.get("days")
        if days is not None and not 0 < float(days) <= 36_600:
            raise ValueError("days are a number above nothing")
        since = None if days is None else self.wall_ms() - round(float(days) * 86_400_000)
        self.emit({"type": "across", "id": c.get("id"), "days": days,
                   **review.across(self.store, since)})

    async def cmd_car_test(self, c: dict) -> None:
        """the cars tested in practice, ranked: over every session or the last so many days,
        for one group of cars or all, by the weights given or the usual ones."""
        days = c.get("days")
        if days is not None and not 0 < float(days) <= 36_600:
            raise ValueError("days are a number above nothing")
        since = None if days is None else self.wall_ms() - round(float(days) * 86_400_000)
        self.emit({"type": "car_test", "id": c.get("id"), "days": days,
                   **testing.report(self.store, since, c.get("group") or None, c.get("weights"))})

    async def cmd_car_marks(self, c: dict) -> None:
        """how a car felt at a track, what was decided about it, and notes: the driver's
        marks on a practice session, which need not be the one being followed."""
        stored = self.store.session(int(c["session_id"]))
        if stored.config.mode != PRACTICE:
            raise ValueError("a car is marked on a practice session")
        feel, verdict, notes = testing.marks_given(c.get("feel"), c.get("verdict"), c.get("notes"))
        self.store.set_car_marks(stored.id, feel, verdict, notes, self.wall_ms())

    async def cmd_race_estimate(self, c: dict) -> None:
        """the laps and fuel a race of a given length would come to, from one session's
        average lap and fuel a lap. a length of time or a number of laps."""
        minutes, laps = c.get("minutes"), c.get("laps")
        if (minutes is None) == (laps is None):
            raise ValueError("give the race as minutes or as laps, one of the two")
        if minutes is not None and not 0 < float(minutes) <= 24 * 60:
            raise ValueError("a race is more than no minutes and at most 24 hours")
        if laps is not None and not 1 <= int(laps) <= 2000:
            raise ValueError("a race is between 1 and 2000 laps")
        self.emit({"type": "race_estimate", "id": c.get("id"), **review.race_estimate(
            self.store, int(c["session_id"]),
            None if minutes is None else round(float(minutes) * 60_000),
            None if laps is None else int(laps))})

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

    async def cmd_tyres_leave(self, c: dict) -> None:
        """let tyres stand as the tracker took them to be, and stop asking about them."""
        self.require_session().leave_tyres()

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

    async def cmd_surface(self, c: dict) -> None:
        """the track is dry or wet from here on, whatever the weather entered makes it."""
        self.require_session().set_surface(c.get("surface"))

    # race settings kept under a name

    def saved(self) -> dict:
        tracks, cars = catalog.tracks(), catalog.cars()
        return {"type": "saved", "saved": [
            {"name": kept.name, "settings": parse_settings(kept.settings).as_dict(),
             "tyre_life": kept.tyre_life, "duration_ms": kept.duration_ms,
             "race_laps": kept.race_laps, "track_id": kept.track_id,
             "track": tracks[kept.track_id].name if kept.track_id in tracks else None,
             "car": cars.get(kept.car_code), "saved_wall_ms": kept.saved_wall_ms}
            for kept in self.store.kept_settings()]}

    async def cmd_saved(self, c: dict) -> None:
        self.emit(self.saved())

    async def cmd_save_as(self, c: dict) -> None:
        name = " ".join(str(c.get("name") or "").split())
        if not 1 <= len(name) <= 60:
            raise ValueError("give the settings a name of up to 60 characters")
        session = self.session
        if c.get("settings") is None and session is None:
            raise ValueError("there are no settings to keep: enter some, or start a session")
        minutes = float(c.get("minutes") or 0)
        laps = int(c["laps"]) if c.get("laps") else None
        duration_ms = round(minutes * 60_000) if minutes and laps is None else None
        track_id = car_code = None
        if c.get("settings") is not None:
            settings = parse_settings(c["settings"])
            tyre_life = self.checked_tyre_life(c.get("tyre_life"))
        else:
            stored = self.store.session(session.session_id)
            settings, tyre_life = session.settings, stored.tyre_life
            if stored.config.mode == RACE and not session.warm_up:
                duration_ms, laps = stored.config.duration_ms, stored.config.race_laps
        if session is not None:
            track_id, car_code = session.track_id, session.car_code
        if duration_ms is not None and not 0 < duration_ms <= 24 * 3_600_000:
            raise ValueError("a race is 24 hours at most")
        if laps is not None and not 0 < laps <= 9999:
            raise ValueError("a race is from 1 to 9999 laps")
        self.store.keep_settings(name, settings.as_dict(),
                                 {code: life for code, life in tyre_life.items() if life},
                                 duration_ms, laps, track_id, car_code)
        self.emit(self.saved())

    async def cmd_saved_drop(self, c: dict) -> None:
        if not self.store.drop_settings(str(c.get("name") or "")):
            raise ValueError(f"no settings are kept as {c.get('name')!r}")
        self.emit(self.saved())

    async def cmd_saved_use(self, c: dict) -> None:
        """the settings kept under a name, given to the session attached. its race length
        with them where this is a race that has none: what the game says, or the driver
        has said, is not overridden."""
        session = self.require_session()
        kept = next((k for k in self.store.kept_settings()
                     if k.name.lower() == str(c.get("name") or "").lower()), None)
        if kept is None:
            raise ValueError(f"no settings are kept as {c.get('name')!r}")
        session.set_settings(parse_settings(kept.settings).as_dict())
        current = self.store.session(session.session_id).tyre_life
        for code, laps in self.checked_tyre_life(kept.tyre_life).items():
            if laps is not None and current.get(code) != laps:
                session.set_tyre_life(code, laps)
        config = session.config
        if config.mode == RACE and config.race_laps is None and config.duration_ms is None \
                and (kept.race_laps or kept.duration_ms):
            session.set_race_length(laps=kept.race_laps, duration_ms=kept.duration_ms,
                                    as_race=not session.warm_up)
        self.store.log_event(session.session_id, "saved_settings_used", {"name": kept.name},
                             session.clock.real_elapsed_ms())

    async def cmd_setup(self, c: dict) -> None:
        """the car's own settings from here on: traction control, brake balance, abs, a note."""
        self.require_session().set_car_setup(c.get("setup"))

    async def cmd_note(self, c: dict) -> None:
        """something the driver wants looked at, kept with where the session was when it was said."""
        text = str(c.get("text") or "").strip()
        if not text:
            raise ValueError("the note is empty")
        entry = {"wall_ms": self.wall_ms(), "text": text[:2000], "session": None}
        if self.session is not None:
            run, lap = lap_in_progress(self.store, self.session.session_id)
            entry.update(session=self.session.session_id, run=run, lap=lap,
                         mode=self.session.config.mode,
                         elapsed_ms=self.session.clock.real_elapsed_ms())
            self.store.log_event(self.session.session_id, "driver_note", {
                "text": entry["text"], "run": run, "lap": lap}, entry["elapsed_ms"])
        # also in a file of their own, so that a note made with no session is kept too
        with open(self.database.parent / "notes.jsonl", "a", encoding="utf-8") as notes:
            notes.write(json.dumps(entry) + "\n")
        self.emit({"type": "notice", "message": f"note kept: {text[:80]}"})

    async def cmd_export(self, c: dict) -> None:
        """a copy of everything recorded, put where it can be handed over: the Downloads folder."""
        target = Path(c["to"]).expanduser() if c.get("to") else Path.home() / "Downloads"
        if not target.is_dir():
            raise ValueError(f"there is no folder {target} to copy into")
        target = target / "gt7-test-data"
        (target / "captures").mkdir(parents=True, exist_ok=True)
        if self.capture is not None:
            self.capture.flush()
        self.store.backup(target / "sessions.db")
        copied = 0
        for path in sorted(self.captures.glob("*.gt7cap")):
            there = target / "captures" / path.name
            if not there.exists() or there.stat().st_size != path.stat().st_size:
                shutil.copyfile(path, there)
                copied += 1
        notes = self.database.parent / "notes.jsonl"
        if notes.exists():
            shutil.copyfile(notes, target / "notes.jsonl")
        self.emit({"type": "notice", "message": f"copied to {target}: the sessions, "
                   f"{copied} new recordings and the notes"})

    async def cmd_take_as_race(self, c: dict) -> None:
        """laps taken for a warm-up are the race after all: a timed race from a rolling start
        cannot be told from a car leaving the pits."""
        self.require_session().take_as_race()

    async def cmd_take_as_laps(self, c: dict) -> None:
        """what was taken for a race is not one."""
        self.require_session().take_as_laps()

    def race_laps_by(self, session: SessionTracker) -> str | None:
        if session.config.race_laps is None:
            return None
        length = self.store.last_event(session.session_id, "race_length_set")
        said = None if length is None else length.payload
        return "game" if said and said.get("by") == "game" and "laps" in said else "driver"

    async def cmd_race_length(self, c: dict) -> None:
        """how long the race is, said with the session running: for a race the game gives
        no distance for and none was typed at the start."""
        minutes = float(c.get("minutes") or 0)
        self.require_session().set_race_length(
            laps=int(c["laps"]) if c.get("laps") else None,
            duration_ms=round(minutes * 60_000) if minutes else None)

    async def cmd_tyre_life(self, c: dict) -> None:
        """how many laps the driver expects a set of this compound to last."""
        laps = None if c.get("laps") is None else int(c["laps"])
        self.require_session().set_tyre_life(str(c["compound"]), laps)

    def _stint(self, session, c: dict) -> tuple[int, int]:
        """the stint a command is about, which has to be one practice found."""
        run, from_lap = int(c["run"]), int(c["from_lap"])
        if not any((s.run, s.from_lap) == (run, from_lap) for s in practice.findings(session).stints):
            raise ValueError("there is no such stint in this session")
        return run, from_lap

    async def cmd_tyre_wear(self, c: dict) -> None:
        """what was left of the tyres after a stint, and the laps they had done: read off a
        photograph by the page, or typed. the part of the photograph with the bars comes
        with it, to be looked at again."""
        session = self.require_session()
        run, from_lap = self._stint(session, c)
        left, laps = cartest.wear_given(c.get("left") or {}, c.get("laps"))
        photo, marks = None, []
        if c.get("photo"):
            photo = base64.b64decode(str(c["photo"]), validate=True)
            if len(photo) > PHOTO_LIMIT or photo[:3] != b"\xff\xd8\xff":
                raise ValueError("the photograph is kept as a jpeg of the tyre bars, cut down")
            for one in (c.get("marks") or [])[:4]:
                if one.get("key") not in cartest.CORNERS or not all(
                        isinstance(one.get(k), (int, float)) and 0 <= one[k] <= 1 for k in "xywh"):
                    raise ValueError("a mark is where one tyre's bar is in the photograph")
                marks.append({"key": one["key"], **{k: round(float(one[k]), 4) for k in "xywh"}})
        elif c.get("keep_photo"):
            # the figures were put right and no new photograph chosen: the one kept stays
            photo = self.store.tyre_photo(session.session_id, run, from_lap)
            marks = next((kept.marks for kept in self.store.tyre_wear(session.session_id)
                          if (kept.run, kept.from_lap) == (run, from_lap)), [])
        self.store.set_tyre_wear(session.session_id, run, from_lap, left, laps, self.wall_ms(), photo, marks)

    async def cmd_tyre_wear_drop(self, c: dict) -> None:
        session = self.require_session()
        self.store.drop_tyre_wear(session.session_id, int(c["run"]), int(c["from_lap"]))

    async def cmd_tyre_photo(self, c: dict) -> None:
        """the photograph kept with a reading of the tyres, for the page to show again."""
        session = self.require_session()
        photo = self.store.tyre_photo(session.session_id, int(c["run"]), int(c["from_lap"]))
        self.emit({"type": "tyre_photo", "id": c.get("id"), "run": int(c["run"]),
                   "from_lap": int(c["from_lap"]),
                   "photo": None if photo is None else base64.b64encode(photo).decode()})

    async def cmd_catalog(self, c: dict) -> None:
        """the tracks there are to choose from, for when the car's path names none."""
        tracks = sorted(catalog.tracks().values(), key=lambda t: (t.venue or t.name, t.name))
        self.emit({"type": "catalog", "revision": catalog.revision(), "tracks": [
            {"id": t.id, "name": t.name, "venue": t.venue or t.name, "country": t.country,
             "sectors": t.sectors} for t in tracks]})

    async def cmd_reference(self, c: dict) -> None:
        """the lap to beat on the live delta: "lap_id" names any lap kept packet by packet, of
        any session; null goes back to this session's fastest lap on the tyres fitted."""
        self.require_session().set_reference(c.get("lap_id"))
        self.dirty.set()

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
        asked = session.tyres_asked_about()
        if asked is not None:
            asked = {**asked,
                     "name": tyre_rules.COMPOUNDS.get(asked["compound"], asked["compound"]),
                     # what the race allows, for the buttons; empty when nothing was given
                     "usable": list(settings.usable_tyres)}
        tracks = catalog.tracks()
        track = tracks.get(session.track_id)
        offered = weather_rules.offered(track)
        said = [e for e in self.store.conditions(session.session_id) if e.kind == "track"]
        blocks = settings.weather_blocks
        race_ms = outlook.elapsed_ms if session.racing and outlook.status == RUNNING else None
        block = weather_rules.block_at(blocks, race_ms or 0)
        in_force = session.weather_now(settings, race_ms)

        def share(value):
            return None if value is None else round(float(value) * 100, 2)
        stop_base, refuel_lps, stop_measured = session.stop_model()
        fitted_so_far = {s.compound for s in tyre_sets
                         if s.run == run and s.from_lap <= current_lap}
        stint = session.stint(outlook, None if packet is None else packet.fuel_level,
                              None if packet is None else packet.fuel_capacity)
        names = tyre_rules.COMPOUNDS
        stop_now = session.stop_now(outlook, stint, None if packet is None else packet.fuel_level,
                                    None if packet is None else packet.fuel_capacity)

        def compound(lap) -> str | None:
            tyre_set = tyre_rules.fitted(tyre_sets, lap.run, lap.lap_number)
            return None if tyre_set is None else tyre_set.compound

        mode = session.config.mode
        # laps with no race on are shown as both, until the driver says which
        found = practice.findings(session) if mode == PRACTICE or session.warm_up else None
        runs = practice.qualifying(laps, tyre_sets, pit_stops, run) \
            if mode == QUALIFYING or session.warm_up else None
        sector_times = session.sector_times()
        offer = self.practice_offer(session)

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
                # the port listened on when another program passes the telemetry on
                "relay_port": self.relay_port,
                "port": receiver.telemetry_port if receiver else None,
                # another program on this computer holds that port
                "port_taken": bool(receiver and receiver.port_taken),
                "age_ms": None if receiver is None or packet is None else data_age_ns(
                    receiver.pipeline.state.latest_received_ns, receiver.clock_ns()) // 1_000_000,
                "bound": bool(receiver and receiver.local_port),
                "accepted": stats.accepted if stats else 0,
                "missed": stats.missed if stats else 0,
                "rejected": stats.rejected if stats else 0,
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
                # race, practice or qualifying
                "mode": mode,
                "status": outlook.status,
                "finished": outlook.finished,
                # the lap a session joined on when it did not see the start. in a race the
                # session clock is then an estimate
                "joined_on_lap": session.joined_on_lap,
                # false for a race handed over to from practice or qualifying: it waits for
                # its own start, whatever lap the game is on
                "joins_under_way": session.joins_under_way,
                # a timed race has a duration, a lap race a number of laps; a session may have
                # neither, and then nothing is projected
                "duration_ms": None if session.warm_up else session.config.duration_ms,
                "race_laps": outlook.race_laps,
                # whether the game said how many laps, or the driver did
                "race_laps_by": self.race_laps_by(session),
                # laps with no race on, in a session set up for races: nothing is counted
                # down, and the race is followed by itself when its grid forms
                "warm_up": session.warm_up,
                # what the driver calls such laps: practice, qualifying, or null
                "named": session.named if session.warm_up else None,
                # sessions begin and end by themselves here
                "by_itself": self.follower is not None and mode == RACE,
                # waiting for the start, with the car seen on a grid; and a race still running
                # here that the game has taken the car out of
                "on_grid": session.on_grid,
                "left_race": session.left_the_race and not outlook.finished,
                # how lap 1 began, standing or rolling, where it was seen
                "start": session.start_kind,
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
                # the place in the race and the cars in it, as the game reports them. seen to
                # follow the race in single-player races; None where the game gives none
                "position": packet.pre_race_position if packet.pre_race_car_count > 0
                and packet.pre_race_position > 0 and packet.car_on_track else None,
                "cars": packet.pre_race_car_count if packet.pre_race_car_count > 0 else None,
                # from where the car leaves the track for the pits to where it rejoins
                "in_pit": session.in_pit,
                # surface temperature, front left, front right, rear left, rear right
                "tyre_temps": [round(t, 1) for t in packet.tyre_temps],
            },
            "laps": [
                {"id": l.id, "run": l.run, "number": l.lap_number, "duration_ms": l.duration_ms,
                 "kind": l.kind, "excluded": l.excluded, "corrected": l.corrected,
                 # how long all four wheels were off the road, None where the packets did not
                 # say; barred is not to be the fastest lap for it, unless the driver allows it
                 "off_road_ms": l.off_road_ms, "barred": l.barred,
                 "source": l.source, "fuel_level": l.fuel_level, "tyre_temps": l.tyre_temps,
                 "compound": compound(l),
                 # dry or wet, where the weather or the driver had said by then
                 "surface": session.conditions_at(l.run, l.lap_number, said).get(SURFACE)
                 if said else None,
                 "at_stop": (l.run, l.lap_number) in at_stop,
                 "counts_for_pace": (l.run, l.lap_number) in counted,
                 # whether every packet of the lap was kept: {"cmd": "trace"} fetches it
                 "traced": l.id in traced,
                 # the place in the race as the lap ended, where the game gave one
                 "position": l.position, "cars": l.cars}
                for l in laps
            ],
            # entered by the driver, never read from telemetry
            "tyres": {
                "run": run,
                "lap_in_progress": current_lap,
                # estimate from speed: how far round the lap the car is
                "lap_fraction": None if lap_fraction is None else round(lap_fraction, 3),
                "next_from_lap": session.lap_for_new_tyres(),
                # practice and qualifying, in the pits after a run: a tap now is for the next
                # run, and this is what has been tapped for it
                "between_runs": session.between_runs(),
                "next_run": next(({"id": s.id, "compound": s.compound,
                                   "name": tyre_rules.COMPOUNDS.get(s.compound, s.compound)}
                                  for s in tyre_sets if s.run == run + 1), None),
                "current_set_id": None if current_set is None else current_set.id,
                "sets": [
                    {"id": s.tyre_set.id, "run": s.tyre_set.run, "from_lap": s.tyre_set.from_lap,
                     "compound": s.tyre_set.compound,
                     "name": tyre_rules.COMPOUNDS.get(s.tyre_set.compound, s.tyre_set.compound),
                     # None when the driver entered them; else why they were taken to be these:
                     # only, other, same (asked about) or left (asked about and left so)
                     "assumed": s.tyre_set.assumed,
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
                # the change the driver is asked about: its first lap, and the compound the
                # tyres are taken to be meanwhile, if any
                "asked_about": asked,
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
                # not measured in this session yet: the figure brought from practice
                "expected": stint.fuel_use.per_lap is not None and not stint.fuel_use.laps_used,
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
            # ahead of or behind the lap to beat, here and sector by sector
            "delta": (delta := session.delta()),
            # with no lap to beat: the compound one is waited for on, and whether there are
            # laps on another that are not it
            "delta_waits": None if delta is not None else {
                "compound": session.beat_on, "elsewhere": session.beat_elsewhere,
                "surface": session.beat_surface},
            # each lap through the game's own sectors, where the layout is calibrated
            "sector_times": recent(sector_times),
            # practice: each stint and each compound, with a stint length the pace points to
            "practice": None if found is None else findings_dict(
                found, stored.tyre_life, self.store.tyre_wear(session.session_id)),
            # qualifying: the laps run by run, and the best of them
            "qualifying": None if runs is None else {
                "run": run,
                # the first lap of a run is driven out of the pits
                "on": None if outlook.status != RUNNING else "pits" if session.in_pit
                else "out" if current_lap == 1 else "timed",
                "best": None if runs.best is None else {
                    "run": runs.best[0], "lap": runs.best[1], "ms": runs.best[2],
                    "lap_id": runs.best[3]},
                "theoretical_best_ms": None if sector_times is None
                else sector_times["theoretical_best_ms"],
                "runs": [{"run": r.run, "compound": r.compound, "best_ms": r.best_ms,
                          "laps": [{"id": l.lap_id, "number": l.number, "ms": l.ms, "out": l.out,
                                    "counts": l.counts} for l in r.laps]} for r in runs.runs],
            },
            # a race in a car and at a track that were practised: what practice found, to
            # take as the starting figures or not
            "practice_offer": offer,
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
            # what to do at a stop: the one being made, or one at the end of this lap
            "stop_now": None if stop_now is None else {
                "open": stop_now.open,
                "per_lap": None if stop_now.per_lap is None else round(stop_now.per_lap, 3),
                "fuel": None if stop_now.fuel is None else {
                    "leave_with": round(stop_now.fuel.leave_with, 2),
                    "add": round(stop_now.fuel.add, 2),
                    "tank": round(stop_now.fuel.tank, 2),
                    "reaches_flag": stop_now.fuel.reaches_flag,
                    "stops_after": stop_now.fuel.stops_after,
                    "one_more": None if stop_now.fuel.one_more is None
                    else round(stop_now.fuel.one_more, 2)},
                "fit": [{"compound": code, "name": names[code]} for code in stop_now.fit],
                "why": stop_now.why,
                "from_lap": stop_now.from_lap,
                "chosen": None if stop_now.chosen is None else {
                    "id": stop_now.chosen.id, "compound": stop_now.chosen.compound,
                    "name": names[stop_now.chosen.compound],
                    "from_lap": stop_now.chosen.from_lap, "assumed": stop_now.chosen.assumed},
                "taken": None if stop_now.taken is None else {
                    "compound": stop_now.taken[0], "name": names[stop_now.taken[0]],
                    "why": stop_now.taken[1]},
            },
            # the game's race settings as entered, and where the race stands against them
            "settings": settings.as_dict(),
            # the weather entered: what is in force, the track it makes and what the driver
            # has said of it, and what this layout offers
            "weather": {
                "now": None if in_force is None else {
                    "code": in_force, "words": weather_rules.WEATHER[in_force],
                    "surface": weather_rules.surface(in_force)},
                # custom weather: which block the race is in, and the one after it
                "block": block, "blocks": len(blocks),
                "next": None if block is None or block + 1 >= len(blocks) else {
                    "code": blocks[block + 1], "words": weather_rules.WEATHER[blocks[block + 1]],
                    "in_ms": None if race_ms is None
                    else (block + 1) * weather_rules.BLOCK_MS - race_ms},
                # dry or wet from the lap in progress; None while nothing has said
                "surface": session.conditions_now().get(SURFACE) if said else None,
                "rain": offered["rain"], "offered": offered["weather"], "times": offered["times"],
                "against": weather_rules.against(settings, track),
            },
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
                # dry or wet, and whether the pace is from laps on a track like that
                "surface": outlook.surface,
                "pace_on_surface": outlook.pace_on_surface,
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
