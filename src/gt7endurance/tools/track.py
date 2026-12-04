"""track a session from the terminal.

    python -m gt7endurance.tools.track [ps5-ip] <minutes>    new session
    python -m gt7endurance.tools.track [ps5-ip]              resume the running session
    python -m gt7endurance.tools.track end                   end the running session
    python -m gt7endurance.tools.track tyres <compound> [lap]   say which tyres are on

a new session needs only its length. the car and the track are recognised
from telemetry, and the clock starts by itself when the game's lap counter
goes from 0 to 1, so launch this before the race starts. to start the clock
at once instead (joining a race in progress), add the word now:

    python -m gt7endurance.tools.track [ps5-ip] <minutes> now

ctrl-c leaves the session running; the same command without the minutes picks
it up again. sessions are stored in data/sessions.db. the ip can also come
from the GT7_IP environment variable, and with neither the network is
searched for the console.

the game does not report the tyre compound, so tyres is how the tracker is
told: from a second terminal, while the session runs, with one of CH CM CS SH
SM SS RH RM RS IM W DIRT SNOW. it applies from the lap being driven unless a
lap number is given.

every packet received is also saved, still encrypted, to a .gt7cap file under
data/captures, about 66 mb an hour. those files are what the tracker's
behaviour is checked against afterwards.
"""

import asyncio
import os
import sys
import time
from pathlib import Path

from gt7endurance.calc import pace as pace_calc
from gt7endurance.storage.store import SessionConfig, Store
from gt7endurance.telemetry import LinkStatus, TelemetryPipeline, TelemetryReceiver, asked_for
from gt7endurance.telemetry.capture import CaptureWriter
from gt7endurance.telemetry.discover import find_address
from gt7endurance.tools.watch import format_lap
from gt7endurance.tracking import tyres as tyre_rules
from gt7endurance.tracking.clock import NOT_STARTED
from gt7endurance.tracking.session import Outlook, SessionTracker, lap_in_progress, set_tyres

DATABASE = Path("data") / "sessions.db"
CAPTURES = Path("data") / "captures"


def format_clock(ms: int | None) -> str:
    if ms is None:
        return "--:--:--"
    seconds = ms // 1000
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def tyre_text(session: SessionTracker, lap_number: int) -> str:
    stored = [l for l in session.store.laps(session.session_id) if l.lap_number == lap_number]
    if not stored:
        return ""
    tyre_set = tyre_rules.fitted(session.store.tyre_sets(session.session_id), stored[-1].run,
                                 lap_number)
    compound = "" if tyre_set is None else f"  on {tyre_set.compound}"
    temps = stored[-1].tyre_temps
    if temps is None:
        return compound
    average = "/".join(f"{t:.0f}" for t in temps["average"])
    peak = "/".join(f"{t:.0f}" for t in temps["peak"])
    partial = "" if temps["complete"] else ", part of the lap"
    return f"{compound}  tyres fl/fr/rl/rr avg {average} peak {peak}{partial}"


def projection_text(outlook: Outlook) -> str:
    if outlook.finished:
        return f"race complete: {outlook.completed_laps} laps"
    choice = outlook.choice
    if choice.pace_ms is None:
        return "no projection yet: no timed lap and no expected lap time"
    source = {
        pace_calc.ROLLING: f"average of last {choice.laps_used}",
        pace_calc.EXPECTED: "expected lap time, no laps yet",
    }.get(choice.source, choice.source)
    if outlook.pace_on_compound:
        source += f" on {outlook.compound}"
    pace = f"at {format_lap(round(choice.pace_ms))} ({source})"

    if outlook.prediction is None:
        return (f"projected {outlook.fewest.race_additional_laps} to "
                f"{outlook.most.race_additional_laps} more laps {pace}, lap progress unknown")
    p = outlook.prediction
    text = f"projected {p.race_additional_laps} more laps, {p.race_total_laps} at the flag, {pace}"
    if outlook.fewest.race_additional_laps != outlook.most.race_additional_laps:
        text += (f"; {outlook.fewest.race_additional_laps} to {outlook.most.race_additional_laps} "
                 "across recent lap times")
    if outlook.stops_included:
        text += (f"; includes {outlook.stops_included} stop"
                 f"{'' if outlook.stops_included == 1 else 's'} still to make at "
                 f"~{outlook.stop_loss_ms / 1000:.0f} s each")
    if p.lap_in_progress_at_expiry:
        text += (f"; {p.additional_laps} before the time runs out, plus the lap in progress "
                 "then")
    return text


def stint_text(session: SessionTracker, outlook: Outlook, packet) -> str:
    stint = session.stint(outlook, None if packet is None else packet.fuel_level,
                          None if packet is None else packet.fuel_capacity)
    parts = []
    if stint.fuel is not None:
        parts.append(f"fuel ~{stint.fuel_use.per_lap:.2f} l a lap, ~{stint.fuel.laps_in_tank:.1f} "
                     f"laps in the tank, to the end of lap {stint.fuel.last_lap}")
    if stint.tyres is not None:
        parts.append(f"tyres to the end of lap {stint.tyres.last_lap}")
    if stint.next_stop is not None:
        parts.append(f"next stop by lap {stint.next_stop.by_lap} for {stint.next_stop.reason}")
    elif stint.stops_needed == 0:
        parts.append("no stop needed")
    return "; ".join(parts)


def status_lines(session: SessionTracker, receiver: TelemetryReceiver) -> list[str]:
    link = receiver.status()
    if session.clock.status == NOT_STARTED:
        seen = session.armed_lap_count
        if seen is not None and seen >= 1:
            return [f"{link.value:<12} the game is already on lap {seen}; the clock will start "
                    "at the next race start. to start it now, rerun with: <ip> <minutes> now"]
        return [f"{link.value:<12} waiting for the race to start (lap counter 0 to 1)"]

    packet = receiver.pipeline.state.latest
    live = packet is not None and link is LinkStatus.CONNECTED
    outlook = session.outlook(packet.packet_id if live else None,
                              fuel_level=None if packet is None else packet.fuel_level,
                              fuel_capacity=None if packet is None else packet.fuel_capacity)
    line = (f"{link.value:<12} elapsed {format_clock(outlook.elapsed_ms)}  "
            f"remaining {format_clock(outlook.remaining_ms)}  laps completed {outlook.completed_laps}")
    if live and outlook.current_lap_elapsed_ms is not None:
        line += f"  current lap ~{format_lap(outlook.current_lap_elapsed_ms)} (estimate)"
    lines = [line, f"             {projection_text(outlook)}"]
    stint = stint_text(session, outlook, packet)
    if stint:
        lines.append(f"             {stint} (estimates)")
    return lines


async def run(ip: str, session: SessionTracker) -> None:
    def print_lap(lap) -> None:
        time_text = format_lap(lap.duration_ms) if lap.duration_ms is not None else "time missing"
        note = "" if lap.kind == "normal" else f" ({lap.kind} lap, not used for pace)"
        print(f"  lap {lap.lap_number}: {time_text}{note}  fuel {lap.fuel_level:.2f}"
              f"{tyre_text(session, lap.lap_number)}", flush=True)

    session.on_lap = print_lap
    session.on_change = lambda message: print(message, flush=True)
    CAPTURES.mkdir(parents=True, exist_ok=True)
    name = time.strftime(f"session-{session.session_id}-%Y%m%d-%H%M%S.gt7cap")
    with CaptureWriter(CAPTURES / name) as capture:
        print(f"saving packets to {capture.path}", flush=True)
        receiver = TelemetryReceiver(ip, TelemetryPipeline(on_sample=session.on_sample),
                                     on_datagram=capture.write, **asked_for())
        task = asyncio.create_task(receiver.run())
        try:
            while not task.done():
                await asyncio.sleep(5)
                capture.flush()
                print("\n".join(status_lines(session, receiver)), flush=True)
                if receiver.handler_errors:
                    print(f"             warning: {receiver.handler_errors} handler errors, "
                          f"last: {receiver.last_error}", flush=True)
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

    if args[:1] == ["tyres"] and len(args) in (2, 3):
        if running is None:
            raise SystemExit("no session is running")
        compound = args[1].upper()
        from_lap = int(args[2]) if len(args) == 3 else lap_in_progress(store, running.id)[1]
        try:
            set_tyres(store, running.id, compound, from_lap)
        except ValueError as error:
            raise SystemExit(str(error))
        print(f"session {running.id}: {tyre_rules.COMPOUNDS[compound]} from lap {from_lap}")
        return

    # an address has dots between its numbers; a race length in minutes does not
    ip = args.pop(0) if args and args[0].count(".") == 3 else os.environ.get("GT7_IP")
    if args and running is not None:
        raise SystemExit(f"session {running.id} is still running; end it first")
    if not args and running is None:
        raise SystemExit(__doc__)
    if args:
        try:
            minutes = float(args[0])
        except ValueError:
            raise SystemExit(__doc__)
    ip = ip or find_address()

    if args:
        config = SessionConfig(duration_ms=round(minutes * 60_000))
        session = SessionTracker.create(store, config)
        if args[1:] == ["now"]:
            session.start()
        print(f"session {session.session_id}: {format_clock(config.duration_ms)}")
    else:
        session = SessionTracker.resume(store, running.id)
        print(f"resumed session {running.id} at {format_clock(session.clock.elapsed_ms())} "
              f"with {len(store.laps(running.id))} laps recorded, "
              f"{session.car or 'car not identified'} at {session.track or 'track not identified'}")

    try:
        asyncio.run(run(ip, session))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
