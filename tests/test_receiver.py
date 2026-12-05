"""receiver tests against a fake console on the loopback interface."""

import asyncio
import socket

import pytest

from builders import build_datagram
from gt7endurance.telemetry.monitor import LinkStatus
from gt7endurance.telemetry.pipeline import TelemetryPipeline
from gt7endurance.telemetry.protocol import KIND_A, KIND_B, KIND_C, KIND_TILDE
from gt7endurance.telemetry.receiver import (
    ARRIVING_NS, FALTERING_NS, TURN, TelemetryReceiver, asked_for,
)

LOOPBACK = "127.0.0.1"
SECOND_NS = 1_000_000_000


class FakeConsole:
    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((LOOPBACK, 0))
        self.sock.setblocking(False)
        self.port = self.sock.getsockname()[1]
        self.heartbeats = []

    def drain(self):
        while True:
            try:
                self.heartbeats.append(self.sock.recvfrom(64))
            except BlockingIOError:
                return self.heartbeats

    def send(self, datagram, port):
        self.sock.sendto(datagram, (LOOPBACK, port))

    def close(self):
        self.sock.close()


async def until(condition, timeout=3.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while not condition():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.005)


class Harness:
    """a running receiver wired to a fake console, with a hand-driven clock."""

    def __init__(self, **options):
        self.console = FakeConsole()
        self.samples = []
        self.now_ns = 0
        self.pipeline = TelemetryPipeline(on_sample=self.samples.append)
        settings = dict(
            bind_host=LOOPBACK,
            telemetry_port=0,
            heartbeat_port=self.console.port,
            heartbeat_interval_s=0.02,
            rebind_delay_s=0.02,
            clock_ns=lambda: self.now_ns,
        )
        settings.update(options)
        self.receiver = TelemetryReceiver(LOOPBACK, self.pipeline, **settings)
        self.task = None

    async def __aenter__(self):
        self.task = asyncio.create_task(self.receiver.run())
        return self

    async def __aexit__(self, *exc):
        self.receiver.stop()
        await asyncio.wait_for(self.task, timeout=3.0)
        self.console.close()

    async def bound(self):
        await until(lambda: self.receiver.local_port is not None)
        return self.receiver.local_port

    async def send(self, **values):
        port = await self.bound()
        before = self.pipeline.stats.datagrams
        self.console.send(build_datagram(**values), port)
        await until(lambda: self.pipeline.stats.datagrams > before)


def run(scenario):
    asyncio.run(scenario())


def test_sends_heartbeats_from_the_telemetry_socket_on_an_interval():
    async def scenario():
        async with Harness() as h:
            port = await h.bound()
            await until(lambda: len(h.console.drain()) >= 3)
            assert all(payload == b"A" for payload, _ in h.console.heartbeats)
            assert all(addr == (LOOPBACK, port) for _, addr in h.console.heartbeats)
            assert h.receiver.heartbeats_sent >= 3

    run(scenario)


@pytest.mark.parametrize("kind", [KIND_A, KIND_B, KIND_TILDE, KIND_C], ids=lambda kind: kind.name)
def test_heartbeat_byte_selects_the_packet_kind(kind):
    async def scenario():
        async with Harness(kind=kind) as h:
            await until(lambda: len(h.console.drain()) >= 1)
            assert h.console.heartbeats[0][0] == kind.heartbeat

    run(scenario)


def test_packets_from_the_console_reach_the_pipeline():
    async def scenario():
        async with Harness() as h:
            assert h.receiver.status() is LinkStatus.WAITING
            h.now_ns = 7 * SECOND_NS
            await h.send(packet_id=100, lap_count=3, last_lap_raw=95_234)
            await h.send(packet_id=101, lap_count=3, last_lap_raw=95_234)

            assert [s.packet.packet_id for s in h.samples] == [100, 101]
            assert h.samples[0].received_ns == 7 * SECOND_NS
            assert h.pipeline.state.latest.last_lap_ms == 95_234
            assert h.receiver.status() is LinkStatus.CONNECTED

    run(scenario)


def test_interruption_is_reported_and_reception_resumes_by_itself():
    async def scenario():
        async with Harness() as h:
            await h.send(packet_id=100, lap_count=3)
            assert h.receiver.status() is LinkStatus.CONNECTED

            h.now_ns += 1 * SECOND_NS
            assert h.receiver.status() is LinkStatus.STALE
            h.now_ns += 30 * SECOND_NS
            assert h.receiver.status() is LinkStatus.DISCONNECTED
            assert h.pipeline.state.latest.lap_count == 3

            sent = h.receiver.heartbeats_sent
            await until(lambda: h.receiver.heartbeats_sent >= sent + 3)

            await h.send(packet_id=1960, lap_count=4)
            assert h.receiver.status() is LinkStatus.CONNECTED
            assert h.pipeline.state.latest.lap_count == 4
            assert h.pipeline.stats.stream_restarts == 0
            assert [s.packet.packet_id for s in h.samples] == [100, 1960]

    run(scenario)


def test_repeated_and_late_datagrams_are_delivered_once():
    async def scenario():
        async with Harness() as h:
            for packet_id in (100, 100, 101, 100, 101, 102):
                await h.send(packet_id=packet_id)
            assert [s.packet.packet_id for s in h.samples] == [100, 101, 102]
            assert h.pipeline.stats.duplicates == 2
            assert h.pipeline.stats.out_of_order == 1

    run(scenario)


def test_garbage_does_not_disturb_reception():
    async def scenario():
        async with Harness() as h:
            port = await h.bound()
            await h.send(packet_id=100)
            for junk in (b"\x00", bytes(296), bytes(5000)):
                before = h.pipeline.stats.datagrams
                h.console.send(junk, port)
                await until(lambda: h.pipeline.stats.datagrams > before)
            await h.send(packet_id=101)

            assert [s.packet.packet_id for s in h.samples] == [100, 101]
            assert h.pipeline.stats.unsupported_length == 2
            assert h.pipeline.stats.bad_magic == 1
            assert h.receiver.handler_errors == 0

    run(scenario)


def test_datagrams_from_other_hosts_are_ignored():
    async def scenario():
        async with Harness() as h:
            await h.bound()
            h.receiver._on_datagram(build_datagram(packet_id=100), ("10.0.0.9", 33739))
            assert h.receiver.ignored_sources == 1
            assert h.pipeline.stats.datagrams == 0
            assert h.samples == []

    run(scenario)


def test_raw_tap_sees_exactly_what_arrived():
    async def scenario():
        tapped = []
        async with Harness(on_datagram=lambda data, now_ns: tapped.append((data, now_ns))) as h:
            port = await h.bound()
            h.now_ns = 42
            datagram = build_datagram(packet_id=100)
            h.console.send(datagram, port)
            h.console.send(b"junk", port)
            await until(lambda: h.pipeline.stats.datagrams == 2)
            assert tapped == [(datagram, 42), (b"junk", 42)]

    run(scenario)


def test_failing_listener_is_counted_and_reception_continues():
    async def scenario():
        seen = []

        def listener(sample):
            seen.append(sample.packet.packet_id)
            if sample.packet.packet_id == 101:
                raise RuntimeError("listener bug")

        async with Harness() as h:
            h.pipeline.on_sample = listener
            for packet_id in (100, 101, 102):
                await h.send(packet_id=packet_id)
            assert seen == [100, 101, 102]
            assert h.receiver.handler_errors == 1
            assert "listener bug" in h.receiver.last_error

    run(scenario)


def test_failing_raw_tap_does_not_stop_packets_reaching_the_pipeline():
    async def scenario():
        def tap(data, now_ns):
            raise OSError("disk full")

        async with Harness(on_datagram=tap) as h:
            for packet_id in (100, 101):
                await h.send(packet_id=packet_id)
            assert [s.packet.packet_id for s in h.samples] == [100, 101]
            assert h.receiver.handler_errors == 2
            assert "disk full" in h.receiver.last_error

    run(scenario)


def test_lost_socket_is_reopened_and_reception_resumes():
    async def scenario():
        async with Harness() as h:
            await h.send(packet_id=100)
            assert h.receiver.binds == 1

            h.receiver._transport.abort()
            await until(lambda: h.receiver.binds == 2 and h.receiver.local_port is not None)

            h.console.heartbeats.clear()
            await until(lambda: len(h.console.drain()) >= 1)
            await h.send(packet_id=101)
            assert [s.packet.packet_id for s in h.samples] == [100, 101]

    run(scenario)


def test_bind_failure_is_retried_until_the_port_is_free():
    async def scenario():
        blocker = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        blocker.bind((LOOPBACK, 0))
        port = blocker.getsockname()[1]

        async with Harness(telemetry_port=port) as h:
            await until(lambda: h.receiver.socket_errors >= 2)
            assert h.receiver.binds == 0
            assert h.receiver.local_port is None
            assert h.receiver.last_error is not None

            blocker.close()
            await until(lambda: h.receiver.binds == 1)
            await h.send(packet_id=100)
            assert len(h.samples) == 1

    run(scenario)


def test_a_port_another_program_holds_is_known_to_be_taken():
    async def scenario():
        blocker = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        blocker.bind((LOOPBACK, 0))
        async with Harness(telemetry_port=blocker.getsockname()[1]) as h:
            await until(lambda: h.receiver.socket_errors >= 1)
            assert h.receiver.port_taken and h.receiver.local_port is None
            blocker.close()
            await until(lambda: h.receiver.binds == 1)
            assert not h.receiver.port_taken

    run(scenario)


def test_telemetry_passed_on_by_another_program_is_taken_and_the_console_is_asked_for_nothing():
    async def scenario():
        async with Harness(relayed=True) as h:
            port = await h.bound()
            # the program passing it on is not the console, and sends from a port of its own
            relay = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            relay.bind((LOOPBACK, 0))
            for packet_id in (100, 101, 102):
                relay.sendto(build_datagram(packet_id=packet_id), (LOOPBACK, port))
            await until(lambda: len(h.samples) == 3)
            assert [s.packet.packet_id for s in h.samples] == [100, 101, 102]
            assert h.receiver.ignored_sources == 0
            # what is not the game's telemetry is refused, and counted
            relay.sendto(b"not a packet", (LOOPBACK, port))
            await until(lambda: h.pipeline.stats.datagrams == 4)
            assert len(h.samples) == 3
            relay.close()
            await asyncio.sleep(0.1)
            assert h.console.drain() == [] and h.receiver.heartbeats_sent == 0

    run(scenario)


def test_stop_ends_the_run_and_releases_the_port():
    async def scenario():
        harness = Harness()
        async with harness as h:
            port = await h.bound()
        assert harness.task.done()
        assert harness.receiver.local_port is None

        again = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        again.bind((LOOPBACK, port))
        again.close()

    run(scenario)


def test_a_receiver_stopped_before_it_has_begun_does_not_run():
    async def scenario():
        harness = Harness()
        task = asyncio.create_task(harness.receiver.run())
        # stopped in the same breath it was started in, as when one console is given up for another
        harness.receiver.stop()
        await asyncio.wait_for(task, timeout=2.0)
        assert harness.receiver.binds == 0
        harness.console.close()

    run(scenario)


def test_one_packet_is_asked_for_at_a_time_and_then_whichever_arrives():
    """asked for two kinds together the ps5 sent the shorter, so they take turns."""
    async def asked(h, count):
        h.console.drain()
        h.console.heartbeats.clear()
        await until(lambda: len(h.console.drain()) >= count)
        return [payload for payload, _ in h.console.heartbeats[:count]]

    async def scenario():
        async with Harness(kind=KIND_C, fallback=KIND_A) as h:
            # nothing arriving: the wanted kind alone, then the fallback alone, and round again
            await until(lambda: len(h.console.drain()) >= 2 * TURN + 2)
            first = [payload for payload, _ in h.console.heartbeats[:2 * TURN + 2]]
            assert first == [b"C"] * TURN + [b"A"] * TURN + [b"C"] * 2

            # the long packet arrives: it alone is asked for from then on
            await h.send(kind=KIND_C, packet_id=1, lap_clock_raw=1234)
            assert h.receiver.receiving_size == KIND_C.size
            assert h.samples[-1].packet.lap_clock_ms == 1234
            assert set(await asked(h, 2 * TURN)) == {b"C"}

            # it stops: turns again, starting with the wanted kind
            h.now_ns += ARRIVING_NS
            assert await asked(h, TURN + 1) == [b"C"] * TURN + [b"A"]

            # the short packet arrives instead. the long one is asked for a few more times, in
            # case the game changes over, and when it does not the short one is settled for
            await h.send(packet_id=2)
            assert h.receiver.receiving_size == KIND_A.size
            assert await asked(h, 2 * TURN + 2) == [b"C"] * TURN + [b"A"] * (TURN + 2)

    run(scenario)


def test_a_stream_someone_else_began_is_asked_to_change_over_once():
    """the console search, or the app before a restart, may have left the short packet arriving."""
    async def asked(h, count):
        h.console.drain()
        h.console.heartbeats.clear()
        await until(lambda: len(h.console.drain()) >= count)
        return [payload for payload, _ in h.console.heartbeats[:count]]

    async def changes_over():
        async with Harness(kind=KIND_C, fallback=KIND_A) as h:
            await h.send(packet_id=1)
            assert (await asked(h, 2))[-1] == b"C"
            # the game changes over: the long one from then on
            await h.send(kind=KIND_C, packet_id=2)
            assert set(await asked(h, 2 * TURN)) == {b"C"}

    async def falters():
        async with Harness(kind=KIND_C, fallback=KIND_A) as h:
            await h.send(packet_id=1)
            assert (await asked(h, 2))[-1] == b"C"
            # no packet since: the game is not keeping the stream going for that heartbeat
            h.now_ns += FALTERING_NS + 1
            assert set(await asked(h, 2 * TURN)) == {b"A"}

    run(changes_over)
    run(falters)


def test_the_tools_ask_for_the_longest_packet_unless_told():
    assert asked_for({}) == {"kind": KIND_C, "fallback": KIND_A}
    assert asked_for({"GT7_PACKET": "A"}) == {"kind": KIND_A}
    assert asked_for({"GT7_PACKET": "~"}) == {"kind": KIND_TILDE}
    assert asked_for({"GT7_PACKET": "nonsense"}) == {"kind": KIND_C, "fallback": KIND_A}
