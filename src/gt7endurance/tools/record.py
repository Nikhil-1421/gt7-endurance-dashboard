"""record raw telemetry datagrams to a capture file.

    python -m gt7endurance.tools.record <ps5-ip> [output.gt7cap]

the ip can also come from the GT7_IP environment variable. stop with ctrl-c.
captures are the reference data for validating the decoder against the game.
"""

import asyncio
import os
import sys
import time

from gt7endurance.telemetry import TelemetryPipeline, TelemetryReceiver
from gt7endurance.telemetry.capture import CaptureWriter


def arguments() -> tuple[str, str]:
    ip = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("GT7_IP")
    if not ip:
        raise SystemExit(__doc__)
    default = time.strftime("gt7-%Y%m%d-%H%M%S.gt7cap")
    return ip, sys.argv[2] if len(sys.argv) > 2 else default


async def record(ip: str, path: str) -> None:
    with CaptureWriter(path) as writer:
        receiver = TelemetryReceiver(ip, TelemetryPipeline(), on_datagram=writer.write)
        task = asyncio.create_task(receiver.run())
        try:
            while not task.done():
                await asyncio.sleep(1)
                writer.flush()
                stats = receiver.pipeline.stats
                print(
                    f"{receiver.status().value:<12} recorded={writer.records} "
                    f"decoded={stats.accepted} missed={stats.missed} -> {path}",
                    flush=True,
                )
        finally:
            receiver.stop()
            await task


def main() -> None:
    try:
        asyncio.run(record(*arguments()))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
