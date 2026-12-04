"""print live telemetry link status once a second.

    python -m gt7endurance.tools.watch [ps5-ip]

the ip can also come from the GT7_IP environment variable. with neither, the
network is searched for the console.
"""

import asyncio
import os
import sys

from gt7endurance.telemetry import (
    LinkStatus, TelemetryPipeline, TelemetryReceiver, asked_for, data_age_ns,
)
from gt7endurance.telemetry.discover import find_address


def console_ip() -> str:
    return sys.argv[1] if len(sys.argv) > 1 else os.environ.get("GT7_IP") or find_address()


def format_lap(ms: int | None) -> str:
    if ms is None:
        return "not set"
    minutes, rest = divmod(ms, 60_000)
    return f"{minutes}:{rest / 1000:06.3f}"


def status_line(receiver: TelemetryReceiver) -> str:
    state = receiver.pipeline.state
    stats = state.stats
    status = receiver.status()
    line = (
        f"{status.value:<12} hb={receiver.heartbeats_sent} ok={stats.accepted} "
        f"missed={stats.missed} dup={stats.duplicates} late={stats.out_of_order} "
        f"rejected={stats.unsupported_length + stats.bad_magic + stats.invalid}"
    )
    packet = state.latest
    if packet is None:
        return line

    age_ms = data_age_ns(state.latest_received_ns, receiver.clock_ns()) // 1_000_000
    label = "live" if status is LinkStatus.CONNECTED else f"last known, {age_ms} ms old"
    flags = "".join(
        letter
        for letter, on in (("T", packet.car_on_track), ("P", packet.paused), ("L", packet.loading))
        if on
    )
    return (
        f"{line} | {label}: lap={packet.lap_count} total={packet.total_laps} "
        f"last={format_lap(packet.last_lap_ms)} best={format_lap(packet.best_lap_ms)} "
        f"fuel={packet.fuel_level:.2f}/{packet.fuel_capacity:.0f} "
        f"speed={packet.speed_kmh:.0f}kmh flags={flags or '-'}"
    )


async def watch(ip: str) -> None:
    receiver = TelemetryReceiver(ip, TelemetryPipeline(), **asked_for())
    task = asyncio.create_task(receiver.run())
    try:
        while not task.done():
            await asyncio.sleep(1)
            print(status_line(receiver), flush=True)
    finally:
        receiver.stop()
        await task


def main() -> None:
    try:
        asyncio.run(watch(console_ip()))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
