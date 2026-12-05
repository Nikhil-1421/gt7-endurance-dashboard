"""telemetry that another program on this computer receives and passes on."""

import asyncio
import socket

import pytest

from builders import build_datagram
from gt7endurance.tools import serve

LOOPBACK = "127.0.0.1"


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.bind((LOOPBACK, 0))
        return probe.getsockname()[1]


async def until(condition, timeout=3.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while not condition():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.005)


def test_a_session_is_followed_from_a_port_another_program_passes_telemetry_to(tmp_path):
    async def scenario():
        said = []
        server = serve.Server(tmp_path, send=said.append)
        port = free_port()
        await server.cmd_new({"cmd": "new", "mode": "practice", "relay_port": port})
        try:
            assert (server.console_ip, server.relay_port) == (None, port)
            await until(lambda: server.receiver.local_port == port)
            relay = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            for packet_id in range(500, 520):
                relay.sendto(build_datagram(packet_id=packet_id, lap_count=1, flags=1,
                                            car_code=3531), (LOOPBACK, port))
            relay.close()
            await until(lambda: server.receiver.pipeline.stats.accepted == 20)
            link = server.state()["link"]
            assert (link["console"], link["relay_port"], link["port"]) == (None, port, port)
            assert link["accepted"] == 20 and not link["port_taken"] and link["asking"] is None
            assert server.hello()["listening"] == {"relay_port": port}
            # nothing was asked of any console
            assert server.receiver.heartbeats_sent == 0
            # every packet is in the recording, as it came
            server.capture.flush()
            assert server.capture.records == 20

            # the dashboard opened again is told nothing new; another port is a new place to listen
            before = server.receiver
            await server.cmd_resume({"relay_port": port})
            assert server.receiver is before
            other = free_port()
            await server.cmd_console({"relay_port": str(other)})
            assert server.relay_port == other and server.receiver is not before
            assert said[-1]["message"] == f"now listening on port {other} for telemetry passed on by another program"
        finally:
            await server.detach()
            server.awake.release()

    asyncio.run(scenario())


def test_the_tracker_says_when_another_program_holds_the_games_port(tmp_path):
    async def scenario():
        server = serve.Server(tmp_path, send=lambda message: None)
        holder = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        holder.bind(("0.0.0.0", 0))
        port = holder.getsockname()[1]
        await server.cmd_new({"cmd": "new", "mode": "practice", "relay_port": port})
        try:
            await until(lambda: server.receiver.socket_errors >= 1)
            link = server.state()["link"]
            assert link["port_taken"] and not link["bound"] and link["port"] == port
            holder.close()
            await until(lambda: server.receiver.local_port == port, timeout=8.0)
            assert not server.state()["link"]["port_taken"]
        finally:
            holder.close()
            await server.detach()
            server.awake.release()

    asyncio.run(scenario())


def test_a_command_names_the_console_or_a_port_and_a_bad_one_is_refused():
    assert serve.source_of({"ip": " 192.168.1.42 "}) == {"ip": "192.168.1.42"}
    assert serve.source_of({"ip": "192.168.1.42", "relay_port": "33741"}) == {"relay_port": 33741}
    assert serve.source_of({"ip": "192.168.1.42", "relay_port": ""}) == {"ip": "192.168.1.42"}
    for bad in ({"relay_port": "80"}, {"relay_port": "simhub"}, {"relay_port": 70000}, {"ip": "PS5"}, {}):
        with pytest.raises(ValueError):
            serve.source_of(bad)
