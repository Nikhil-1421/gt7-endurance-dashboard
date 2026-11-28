"""a stand-in for the ps5, for trying the tools without the game.

    python tests/fake_console.py [lap_seconds]

listens for heartbeats on 127.0.0.1:33739 and streams synthetic packets at
59.94 hz to whoever sent one, stopping 16 s after the last heartbeat. the data is
made up; it exercises the receiver and says nothing about real telemetry.
"""

import math
import socket
import sys
import time

from builders import build_datagram
from gt7endurance.telemetry.protocol import HEARTBEAT_PORT, KINDS

HEARTBEAT_TIMEOUT_S = 16.0
TICK_S = 1001 / 60000
SPEED_MPS = 55.0


def main() -> None:
    lap_s = float(sys.argv[1]) if len(sys.argv) > 1 else 90.0
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("127.0.0.1", HEARTBEAT_PORT))
    sock.setblocking(False)
    kinds = {kind.heartbeat: kind for kind in KINDS}

    client, kind, last_heartbeat = None, None, 0.0
    packet_id, lap_count, last_lap_ms, best_lap_ms = 0, 0, -1, -1
    lap_started = time.monotonic()
    next_tick = time.monotonic()
    print(f"fake console waiting for a heartbeat on udp {HEARTBEAT_PORT}")

    while True:
        try:
            payload, address = sock.recvfrom(64)
            if payload in kinds:
                if client != address:
                    print(f"streaming '{payload.decode()}' packets to {address}")
                client, kind, last_heartbeat = address, kinds[payload], time.monotonic()
        except BlockingIOError:
            pass

        now = time.monotonic()
        if client is not None and now - last_heartbeat > HEARTBEAT_TIMEOUT_S:
            print("no heartbeat, stream stopped")
            client = None

        packet_id += 1
        if now - lap_started >= lap_s:
            if lap_count > 0:
                last_lap_ms = round((now - lap_started) * 1000)
                best_lap_ms = last_lap_ms if best_lap_ms < 0 else min(best_lap_ms, last_lap_ms)
            lap_count += 1
            lap_started = now

        # round a circle one lap long, so the tools have a racing line to find
        radius = SPEED_MPS * lap_s / (2 * math.pi)
        angle = 2 * math.pi * (now - lap_started) / lap_s

        if client is not None:
            sock.sendto(
                build_datagram(
                    kind,
                    iv_seed=packet_id,
                    packet_id=packet_id,
                    lap_count=lap_count,
                    best_lap_raw=best_lap_ms,
                    last_lap_raw=last_lap_ms,
                    fuel_level=max(0.0, 100.0 - packet_id / 600),
                    speed_mps=SPEED_MPS,
                    position=(radius * math.cos(angle), 0.0, radius * math.sin(angle)),
                    car_code=3531,
                    tyre_temps=(60.0 + packet_id % 600 / 30, 61.0, 58.5, 59.0),
                ),
                client,
            )

        next_tick += TICK_S
        time.sleep(max(0.0, next_tick - time.monotonic()))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
