"""track a session from the terminal: session clock and lap recording.

    python -m gt7endurance.tools.track <ps5-ip> <minutes> <track> <car>
    python -m gt7endurance.tools.track <ps5-ip>          resume the running session
    python -m gt7endurance.tools.track end               end the running session

a new session waits for you to press enter before its clock starts; laps
completed before that are ignored. ctrl-c leaves the session running, so the
same command with only the ip picks it up again. sessions are stored in
data/sessions.db. the ip can also come from the GT7_IP environment variable.
"""

import asyncio
import os
import sys
from pathlib import Path

from gt7endurance.storage.store import SessionConfig, Store
from gt7endurance.telemetry import LinkStatus, TelemetryPipeline, TelemetryReceiver
from gt7endurance.tools.watch import format_lap
from gt7endurance.tracking.clock import RUNNING
from gt7endurance.tracking.session import SessionTracker

DATABASE = Path("data") / "sessions.db"


def format_clock(ms: int | None) -> str:
    if ms is None:
        return "--:--:--"
    seconds = ms // 1000
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def print_lap(lap) -> None:
    time_text = format_lap(lap.duration_ms) if lap.duration_ms is not None else "time missing"
    note = "" if lap.kind == "normal" else f" ({lap.kind} lap)"
    print(f"  lap {lap.lap_number}: {time_text}{note}  fuel {lap.fuel_level:.2f}", flush=True)


def status_line(session: SessionTracker, receiver: TelemetryReceiver) -> str:
    link = receiver.status()
    clock = session.clock
    line = f"{link.value:<12} elapsed {format_clock(clock.elapsed_ms())}  " \
           f"remaining {format_clock(clock.remaining_ms())}"
    packet = receiver.pipeline.state.latest
    if packet is None or link is not LinkStatus.CONNECTED:
        return line
    estimate = session.laps.current_lap_elapsed_ms(packet.packet_id)
    current = f"~{format_lap(estimate)}" if estimate is not None else "unknown"
    return f"{line}  on lap {packet.lap_count}  current lap {current} (estimate)"


async def wait_for_enter() -> None:
    loop = asyncio.get_running_loop()
    pressed = asyncio.Event()
    loop.add_reader(sys.stdin, pressed.set)
    try:
        await pressed.wait()
        sys.stdin.readline()
    finally:
        loop.remove_reader(sys.stdin)


async def run(ip: str, session: SessionTracker) -> None:
    session.on_lap = print_lap
    receiver = TelemetryReceiver(ip, TelemetryPipeline(on_sample=session.on_sample))
    task = asyncio.create_task(receiver.run())
    try:
        if session.clock.status != RUNNING:
            print("press enter to start the session clock")
            await wait_for_enter()
            session.start()
            print("session started")
        while not task.done():
            await asyncio.sleep(5)
            print(status_line(session, receiver), flush=True)
    finally:
        receiver.stop()
        await task


def main() -> None:
    args = sys.argv[1:]
    DATABASE.parent.mkdir(exist_ok=True)
    store = Store(DATABASE)
    running = store.running_session()

    if args == ["end"]:
        if running is None:
            raise SystemExit("no session is running")
        session = SessionTracker.resume(store, running.id)
        session.end()
        print(f"session {running.id} ended at {format_clock(session.clock.elapsed_ms())}, "
              f"{len(store.laps(running.id))} laps recorded")
        return

    ip = args[0] if args else os.environ.get("GT7_IP")
    if not ip:
        raise SystemExit(__doc__)

    if len(args) >= 4:
        if running is not None:
            raise SystemExit(f"session {running.id} is still running; end it first")
        config = SessionConfig(track=args[2], car=args[3],
                               duration_ms=round(float(args[1]) * 60_000))
        session = SessionTracker.create(store, config)
    elif running is not None:
        session = SessionTracker.resume(store, running.id)
        print(f"resumed session {running.id} at {format_clock(session.clock.elapsed_ms())} "
              f"with {len(store.laps(running.id))} laps recorded")
    else:
        raise SystemExit(__doc__)

    try:
        asyncio.run(run(ip, session))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
