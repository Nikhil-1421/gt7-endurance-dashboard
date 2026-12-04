"""record raw telemetry datagrams to a capture file.

    python -m gt7endurance.tools.record [ps5-ip] [output.gt7cap]

the ip can also come from the GT7_IP environment variable, and with neither
the network is searched for the console. stop with ctrl-c.
captures are the reference data for validating the decoder against the game.
"""

import asyncio
import os
import sys
import time

from gt7endurance.telemetry import TelemetryPipeline, TelemetryReceiver, asked_for
from gt7endurance.telemetry.capture import CaptureWriter
from gt7endurance.telemetry.discover import find_address


def arguments() -> tuple[str, str]:
    args = sys.argv[1:]
    # a first word ending in .gt7cap is the output file, with the console left to be found
    ip = args.pop(0) if args and not args[0].endswith(".gt7cap") else None
    default = time.strftime("gt7-%Y%m%d-%H%M%S.gt7cap")
    return ip or os.environ.get("GT7_IP") or find_address(), args[0] if args else default


async def record(ip: str, path: str) -> None:
    with CaptureWriter(path) as writer:
        receiver = TelemetryReceiver(ip, TelemetryPipeline(), on_datagram=writer.write,
                                     **asked_for())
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
