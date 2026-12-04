"""
the live session: packets in, track position, sectors, tyres and deltas out.

one object owns the whole live picture. the dashboard polls it; it never
blocks on the network, because a background thread does the socket work and
hands frames over.

    s = LiveSession("192.168.1.42")
    s.start()
    ...
    s.track          # identified from the car's path, no course id in gt7
    s.position       # where on the lap
    s.tyres          # TyreMonitor
    s.delta          # DeltaTracker
    s.recent_events  # splits and completed laps

gt7 identifies nothing about the circuit in its packets, so the track is
recognised from the shape of the path against the calibrated reference lines.
until enough of a lap has been driven for that to be certain, position and
sector readouts are unavailable and the dashboard says so rather than
inventing them.
"""

import logging
import socket
import threading
import time
from collections import deque

from .map import SectorMap, SectorTimer, Split, LapDone
from .packet import HEARTBEAT, HEARTBEAT_PROBES, RECV_PORT, SEND_PORT, decode
from .tyres import TyreMonitor
from .delta import DeltaTracker

_log = logging.getLogger(__name__)

#: how much driving to collect before trying to name the track
IDENTIFY_SAMPLES = 240          # ~4 s at 60 Hz
#: and how often to try again while it stays unknown
IDENTIFY_RETRY_S = 2.0

#: stationary below this, in km/h
STOPPED_KMH = 3.0
#: stopped this long means the stint is over: pit box, garage or restart
PIT_STOP_S = 4.0


class LiveSession:
    """everything the dashboard needs to know, kept current."""

    def __init__(self, ps_ip, sector_map=None, port=RECV_PORT):
        self.ps_ip = ps_ip
        self.port = port
        self.map = sector_map or SectorMap.load()

        self.frame = None            # most recent Frame
        self.track = None
        self.match = None            # why we think it is that track
        self.position = None         # Position on the lap
        self.timer = None            # SectorTimer, once the track is known
        self.tyres = TyreMonitor()
        self.delta = None            # DeltaTracker, once the track is known

        self.packets = 0
        self.last_packet_at = None
        self.recent_events = deque(maxlen=40)
        self.error = None

        self._path = deque(maxlen=3600)   # a minute of driving to judge by
        self._tried_identify = 0.0
        self._stopped_since = None
        self._sock = None
        self._thread = None
        self._run = False

    # -- lifecycle ---------------------------------------------------------
    def start(self):
        if self._thread:
            return
        self._run = True
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name="gt7-live")
        self._thread.start()

    def stop(self):
        self._run = False
        self._close()
        self._thread = None

    @property
    def connected(self):
        return (self.last_packet_at is not None
                and time.time() - self.last_packet_at < 2.0)

    # -- the network -------------------------------------------------------
    def _loop(self):
        probe = 0
        while self._run:
            try:
                # close the previous socket BEFORE replacing it. assigning over
                # self._sock dropped the only reference to a still-open socket,
                # which kept the port bound and made every retry fail with
                # "address already in use" forever.
                self._close()
                self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                self._sock.bind(("0.0.0.0", self.port))
                self._sock.settimeout(1.0)
                self._beat(HEARTBEAT)
                last_beat = time.time()
                while self._run:
                    try:
                        data, _ = self._sock.recvfrom(4096)
                    except socket.timeout:
                        # nothing coming back: try the other request bytes, in
                        # case this console wants an older packet layout
                        probe += 1
                        self._beat(HEARTBEAT_PROBES[probe % len(HEARTBEAT_PROBES)])
                        last_beat = time.time()
                        continue
                    frame = decode(data)
                    if frame is not None:
                        self.feed(frame)
                    if time.time() - last_beat > 1.0:
                        self._beat(HEARTBEAT)
                        last_beat = time.time()
            except OSError as e:
                # name the error type: "address already in use" and "network
                # unreachable" want completely different fixes, and str(e)
                # alone sent me looking in the wrong place.
                self.error = f"{type(e).__name__}: {e}"
                time.sleep(1.0)
            except Exception as e:
                # a bug in the model must not silently kill the feed thread
                self.error = f"{type(e).__name__}: {e}"
                _log.exception("live session loop failed")
                time.sleep(1.0)
        self._close()

    def _close(self):
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None

    def _beat(self, msg):
        try:
            self._sock.sendto(msg, (self.ps_ip, SEND_PORT))
            self.error = None
        except OSError as e:
            self.error = f"cannot reach {self.ps_ip}:{SEND_PORT} - {e}"

    # -- the model ---------------------------------------------------------
    def feed(self, frame, now=None):
        """fold one frame in. safe to call from a replay as well as the socket."""
        now = time.time() if now is None else now
        self.frame = frame
        self.packets += 1
        self.last_packet_at = now

        if frame.paused:
            return []

        self.tyres.update(frame, now)
        self._watch_for_pit(frame, now)

        self._path.append((frame.x, frame.y, frame.z))
        # keep asking while the answer is still ambiguous. nested layouts look
        # alike until the car reaches the part that differs, so a first guess
        # on the pit straight is not final.
        if self.track is None or (self.match is not None
                                  and not self.match.certain
                                  and not self.timer.laps):
            self._try_identify(now)
            if self.track is None:
                return []

        self.position = self.track.locate(frame.x, frame.y, frame.z,
                                          self.position.index if self.position else None)

        lap_time = frame.lap_time_s
        if lap_time is None:
            # two different causes, same symptom. either the console answered
            # with a short packet layout that has no lap clock at all, or gt7
            # has invalidated the lap in progress and stopped the clock while
            # still sending position. the second is the dangerous one: the
            # timer would keep banking distance against a frozen clock.
            if self.timer is not None and frame.raw_len >= 0x160:
                self.timer.invalidate()
            return []

        events = self.timer.update(lap_time, frame.x, frame.y, frame.z,
                                   last_lap_s=frame.last_lap_s)
        if self.position:
            self.delta.update(lap_time, self.position.dist_m, self.position.sector)

        for ev in events:
            self.recent_events.append(ev)
            if isinstance(ev, Split):
                self.delta.sector_done(ev.sector, ev.time_s)
            elif isinstance(ev, LapDone):
                if ev.complete:
                    self.delta.lap_done(ev.time_s, ev.sectors)
                    self.tyres.lap_done(ev.lap, ev.time_s, ev.sectors)
                else:
                    self.delta.abandon_lap()
        return events

    def _try_identify(self, now):
        if len(self._path) < IDENTIFY_SAMPLES:
            return
        if now - self._tried_identify < IDENTIFY_RETRY_S:
            return
        self._tried_identify = now
        m = self.map.identify(list(self._path))
        if m is None:
            return
        self.match = m
        if m.track is self.track:
            return
        # a changed answer invalidates everything measured against the old
        # layout: its sector boundaries and reference laps are the wrong shape.
        self.track = m.track
        self.timer = SectorTimer(self.track)
        self.delta = DeltaTracker(self.track)
        self.position = None

    def _watch_for_pit(self, frame, now):
        """a stop long enough to change tyres ends the stint.

        gt7 announces neither a pit stop nor a tyre change, so a stationary
        car is the only signal available. it is also what a session restart
        looks like, which wants the same reset."""
        if frame.speed_kmh < STOPPED_KMH:
            if self._stopped_since is None:
                self._stopped_since = now
            elif (now - self._stopped_since > PIT_STOP_S
                  and self.tyres.laps):
                self.tyres.new_stint()
                self._stopped_since = now + 3600  # don't re-fire while parked
        else:
            self._stopped_since = None

    # -- what the dashboard asks for ---------------------------------------
    def snapshot(self):
        """a plain dict of the current state, for a UI to render."""
        f = self.frame
        p = self.position
        out = {
            "connected": self.connected,
            "packets": self.packets,
            "error": self.error,
            "layout": f.layout if f else None,
            "track": self.track.name if self.track else None,
            "certain": self.match.certain if self.match else None,
            "tied": list(self.match.tied) if self.match else [],
            "sectors": self.track.sectors if self.track else None,
            "lap": f.lap if f else None,
            "lap_time_s": f.lap_time_s if f else None,
            "last_lap_s": f.last_lap_s if f else None,
            "best_lap_s": f.best_lap_s if f else None,
            "speed_kmh": f.speed_kmh if f else None,
            "dist_m": p.dist_m if p else None,
            "lap_frac": p.frac if p else None,
            "sector": p.sector if p else None,
            "to_split_m": p.to_split_m if p else None,
            "off_line_m": p.offset_m if p else None,
            "tyre_temp_c": self.tyres.temps,
            "tyre_slip": self.tyres.slips,
            "tyre_stress": self.tyres.stress,
            "front_rear_c": self.tyres.front_rear_balance,
            "left_right_c": self.tyres.left_right_balance,
            "pace_loss": self.tyres.pace_loss(),
            "stint_laps": len(self.tyres.laps),
        }
        if self.delta:
            out["delta_best"] = self.delta.delta_to_best
            out["delta_previous"] = self.delta.delta_to_previous
            out["sector_deltas"] = self.delta.sector_deltas("previous")
            out["best_sector_deltas"] = self.delta.best_sector_deltas()
            out["theoretical_best_s"] = self.timer.theoretical_best_s
            out["best_sectors"] = list(self.timer.best_sectors)
        return out
