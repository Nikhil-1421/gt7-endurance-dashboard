"""ties the clock, the lap tracker and storage together for one session.

laps are recorded only while the session clock is running. everything needed
to carry on after a restart is written to storage as it happens.
"""

import time
from typing import Callable

from gt7endurance.storage.store import SessionConfig, Store
from gt7endurance.telemetry.pipeline import TelemetrySample
from gt7endurance.tracking.clock import RUNNING, SessionClock, wall_clock_ms
from gt7endurance.tracking.laps import LapEvent, LapTracker, TrackerState

GAP_EVENT_PACKETS = 60
SILENCE_EVENT_NS = 1_000_000_000
TOUCH_INTERVAL_NS = 5_000_000_000


class SessionTracker:
    def __init__(self, store: Store, session_id: int, clock: SessionClock, laps: LapTracker):
        self.store = store
        self.session_id = session_id
        self.clock = clock
        self.laps = laps
        self.on_lap: Callable[[LapEvent], None] | None = None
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
            }, clock.elapsed_ms())
        return tracker

    def start(self) -> None:
        self.clock.start()
        self.laps = LapTracker(TrackerState(run=self.laps.run))
        self.store.save_tracker(self.session_id, self.laps.state)
        self.store.save_clock(self.session_id, self.clock.state, "session_started", 0)

    def adjust_clock(self, delta_ms: int) -> None:
        self.clock.adjust(delta_ms)
        self.store.save_clock(self.session_id, self.clock.state, "clock_adjusted",
                              self.clock.elapsed_ms(), {"delta_ms": delta_ms})

    def end(self) -> None:
        self.clock.end()
        self.store.save_clock(self.session_id, self.clock.state, "session_ended",
                              self.clock.elapsed_ms())

    def on_sample(self, sample: TelemetrySample) -> None:
        if self.clock.status != RUNNING:
            return
        elapsed_ms = self.clock.elapsed_ms(sample.received_ns)
        self._log_interruptions(sample, elapsed_ms)

        before = self.laps.state
        laps = self.laps.process(sample)
        after = self.laps.state
        if after.run != before.run:
            self.store.log_event(self.session_id, "game_session_restarted", {
                "run": after.run, "packet_id": sample.packet.packet_id}, elapsed_ms)
        if laps:
            rejected = self.store.record_laps(self.session_id, laps, elapsed_ms, after)
            if self.on_lap is not None:
                for lap in laps:
                    if lap not in rejected:
                        self.on_lap(lap)
        elif after != before:
            self.store.save_tracker(self.session_id, after)

        if self._last_touch_ns is None or sample.received_ns - self._last_touch_ns >= TOUCH_INTERVAL_NS:
            self.store.touch(self.session_id)
            self._last_touch_ns = sample.received_ns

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
