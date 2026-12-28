"""opening the tracker and driving: the console found and followed with nothing pressed.

the tracker listens to the console it listened to last, or looks for one on the
network, and says which of the two it is doing. a session is made when the game
first shows the driver's car on the road, so that opening the tracker and not
driving leaves nothing behind. what kind of session it is, the tracking decides
at each start (see tools/serve.py): a race when the game shows one, laps when not.

nobody has to end a session either. one whose car has not been on the road for an
hour is ended as of when it last was, unless it is a timed race with time left.

used by the downloadable app. with the tracker driven by commands alone nothing
here runs.
"""

import asyncio
import json
from collections import deque
from pathlib import Path

from gt7endurance.storage.store import SessionConfig
from gt7endurance.telemetry import discover
from gt7endurance.telemetry.capture import CaptureWriter
from gt7endurance.tracking.clock import NOT_STARTED

STEP_S = 0.5
# nothing arriving for this long, and the network is asked where the console is; then again
# this often for as long as nothing does
SILENT_S, LOOK_EVERY_S = 6.0, 15.0
# a car off the road for this long is not coming back to the same session
AWAY_MS = 60 * 60 * 1000
# packets kept from before a session is made, to begin its recording with: ten seconds
KEPT = 600
# after a session is ended by hand the next begins with the next time out. a car that is
# left standing and then driven faster than this is out again
MOVING_MPS = 5.0


class Follower:
    def __init__(self, server, path: Path, search=discover.search):
        self.server, self.path, self.search = server, path, search
        # {"ip", "id", "name"} of the console, or {"relay_port"}; None until one is known
        self.source: dict | None = self._read()
        self.consoles: list[dict] = []
        self.notes: list[str] = []
        self.looked = False
        self.power: str | None = None
        self.recent: deque = deque(maxlen=KEPT)
        # a session was ended by hand, and the car has not been off the road or stood since
        self.held = self._stood = False
        # when the car was last seen on the road
        self.seen_wall_ms: int | None = None
        self._before = None
        self._quiet_since: float | None = None
        self._next_look = 0.0

    # which console

    def _read(self) -> dict | None:
        try:
            kept = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return kept if isinstance(kept, dict) and ("ip" in kept or "relay_port" in kept) else None

    def remember(self, ip: str | None = None, relay_port: int | None = None, id: str | None = None,
                 name: str | None = None) -> None:
        if relay_port is not None:
            source = {"relay_port": relay_port}
        else:
            known = self.source if self.source and self.source.get("ip") == ip else {}
            source = {"ip": ip, "id": id or known.get("id"), "name": name or known.get("name")}
        if source == self.source:
            return
        self.source = source
        try:
            self.path.write_text(json.dumps(source), encoding="utf-8")
        except OSError as error:
            self.server.emit({"type": "notice", "message": "the console's address could not be "
                              f"kept for next time: {error}"})

    def where(self) -> dict:
        return {key: self.source[key] for key in ("ip", "relay_port") if key in self.source}

    async def take(self, **source) -> None:
        """listen there from now on. a session still running from before is carried on with."""
        self.remember(**source)
        self.consoles, self.power = [], None
        self._quiet_since = None
        running = self.still_running()
        if running is None:
            await self.server.listen(**self.where())
        else:
            self.seen_wall_ms = self.server.wall_ms()
            await self.server.attach(self.server.resumed(running.id), **self.where())

    # the loop

    async def run(self) -> None:
        while True:
            try:
                await self.step()
            except Exception as error:
                self.server.emit({"type": "error", "cmd": "follow", "id": None,
                                  "message": f"could not follow the console: {error!r}"})
            await asyncio.sleep(STEP_S)

    async def step(self) -> None:
        server = self.server
        if server.session is not None:
            if self.away():
                await self.let_go()
            return
        if server.receiver is None and self.source is not None:
            await self.take(**self.source)
            return
        now = asyncio.get_running_loop().time()
        if server.receiver is not None:
            if server.receiver.status().value == "connected":
                self._quiet_since = None
                return
            self._quiet_since = now if self._quiet_since is None else self._quiet_since
            if "relay_port" in self.source or server.receiver.port_taken \
                    or now - self._quiet_since < SILENT_S:
                return
        if now >= self._next_look:
            await self.look()
            self._next_look = asyncio.get_running_loop().time() + LOOK_EVERY_S

    async def look(self) -> None:
        """ask the network which consoles are there, and take the one it can only be."""
        server, known = self.server, self.source or {}
        found = await self.search(
            also=(known["ip"],) if known.get("ip") else (),
            # a receiver holds the telemetry port, so only the consoles' own answer is asked for
            telemetry_port=None if server.receiver is not None else discover.TELEMETRY_PORT)
        if server.session is not None or (self.source or {}) != known:
            # a session was set up, or a console chosen, while the network was being asked
            return
        self.looked, self.notes = True, list(found.notes)
        self.power, self.consoles = None, []
        here = next((c for c in found.consoles if c.address == known.get("ip")), None)
        if here is not None:
            # the right one, and not sending: in rest mode, or without the game open
            self.power = here.power
            self.remember(ip=here.address, id=here.id, name=here.name)
            return
        moved = next((c for c in found.consoles if c.id and c.id == known.get("id")), None)
        pick = moved or found.pick
        if pick is not None:
            await self.take(ip=pick.address, id=pick.id, name=pick.name or pick.kind)
            self.power = pick.power
        else:
            self.consoles = [c.as_dict() for c in found.consoles]

    # when a session begins

    def on_sample(self, sample) -> None:
        """a packet that arrived with no session to take it."""
        packet = sample.packet
        before, self._before = self._before, sample
        if not packet.car_on_track:
            self.held = False
            return
        if self.held:
            self._stood = self._stood or packet.speed_mps < 0.5
            if not self._stood or packet.speed_mps < MOVING_MPS:
                return
        self.begin(sample, before)

    def begin(self, sample, before=None) -> None:
        server = self.server
        session = server.create(SessionConfig(), {}, {}, None)
        server.store.log_event(session.session_id, "opened", {"by": "the car on the road"})
        capture = CaptureWriter(server.new_capture(session.session_id))
        for data, received_ns in self.recent:
            capture.write(data, received_ns)
        self.recent.clear()
        self.held = self._stood = False
        self.seen_wall_ms = server.wall_ms()
        server.capture = capture
        server.switch(session)
        server.stay_awake()
        if before is not None and not before.packet.car_on_track:
            # so that the session sees the car being put on the road, not found there
            session.on_sample(before)
        session.on_sample(sample)

    # when one is over

    def on_road(self) -> None:
        self.seen_wall_ms = self.server.wall_ms()

    def over(self, stored, seen_wall_ms: int) -> bool:
        """whether the car has been away too long for a running session to go on."""
        now = self.server.wall_ms()
        if now - seen_wall_ms < AWAY_MS:
            return False
        ends = None if stored.config.duration_ms is None or stored.clock.started_wall_ms is None \
            else stored.clock.started_wall_ms + stored.config.duration_ms
        return ends is None or now >= ends

    def away(self) -> bool:
        session = self.server.session
        if self.seen_wall_ms is None:
            self.seen_wall_ms = self.server.wall_ms()
        if session.clock.status == NOT_STARTED and not self.made_itself(session.session_id):
            # set up beforehand by the driver: it waits for as long as it takes
            return False
        return self.over(self.server.store.session(session.session_id), self.seen_wall_ms)

    async def let_go(self) -> None:
        await self.server.finish(at_wall_ms=self.seen_wall_ms)

    def still_running(self):
        """the session left running when the tracker was last closed. one the car has long
        been away from is ended as of when it was last there."""
        server = self.server
        while (running := server.store.running_session()) is not None:
            seen = running.last_alive_wall_ms or running.clock.started_wall_ms
            if not self.over(running, seen):
                return running
            server.resumed(running.id).end(at_wall_ms=seen)
            server.emit({"type": "notice", "message": f"session {running.id}, from an earlier "
                         "day or hours ago, was still running and has been ended"})
        return None

    def made_itself(self, session_id: int) -> bool:
        """whether the tracker made this session and not the driver."""
        return any(self.server.store.last_event(session_id, kind) is not None
                   for kind in ("opened", "follows"))

    def leave(self, session_id: int, recording: Path | None) -> None:
        """a session the tracker made and nothing was driven in is not kept, nor is a
        recording that is that session's alone."""
        store = self.server.store
        if store.session(session_id).clock.started_wall_ms is not None or store.laps(session_id) \
                or not self.made_itself(session_id) \
                or store.last_event(session_id, "driver_note") is not None:
            return
        store.discard(session_id)
        if recording is not None and recording.name.startswith(f"session-{session_id}-"):
            recording.unlink(missing_ok=True)

    # what the page is told while there is no session

    def watching(self) -> dict:
        receiver, source = self.server.receiver, self.source
        arriving = receiver is not None and receiver.status().value == "connected"
        if arriving:
            status = "held" if self.held else "ready"
        elif receiver is not None and receiver.port_taken:
            status = "port_taken"
        elif self.consoles:
            status = "choose"
        elif source is not None:
            status = "silent"
        else:
            status = "none" if self.looked else "looking"
        return {"type": "watching", "status": status, "console": source, "power": self.power,
                "consoles": self.consoles, "notes": self.notes,
                "port": None if receiver is None else receiver.telemetry_port,
                "refused": 0 if receiver is None else receiver.pipeline.stats.rejected}

    def words(self) -> str:
        """the same in a few words, for the app's small window."""
        said = self.watching()
        return {"ready": "Ready: drive, and it records", "held": "Ready for the next time out",
                "looking": "Looking for your PS5", "none": "No PlayStation found yet",
                "choose": "More than one console: choose in the dashboard",
                "port_taken": "Another program is receiving the telemetry",
                "silent": "Waiting for Gran Turismo 7"}[said["status"]]


