"""udp receiver for gt7 telemetry.

gt7 only streams to an address that keeps sending it heartbeats, so the
receiver sends one on a fixed interval for as long as it runs, whether or not
packets are arriving. that is the whole recovery mechanism: when the console
or the network comes back, the stream resumes without any reconnect step.

the heartbeat's byte says which packet the game should send. a receiver can be
given a fallback kind, for a game that does not answer the kind it wants. only
one kind is ever asked for at a time: asked for two together, the ps5 sent the
shorter (seven sessions on 2026-12-04, every packet 296 bytes). so while
nothing is arriving the receiver asks for the wanted kind alone for a few
seconds, then the fallback alone for a few, and so on.

when the fallback kind is what arrives, it may be a stream somebody else
began: the console search asks for telemetry too, and so did whatever ran
before a restart. the receiver then asks for the wanted kind for a few
heartbeats, once, to see whether the game changes over. if the stream falters
instead it goes straight back to asking for what was arriving, and if the
stream simply carries on unchanged it settles for that.
"""

import asyncio
import errno
import os
import time
from typing import Callable

from .monitor import LinkStatus, link_status
from .pipeline import TelemetryPipeline
from .protocol import HEARTBEAT_PORT, KIND_A, KIND_C, KINDS_BY_NAME, TELEMETRY_PORT, PacketKind

HEARTBEAT_INTERVAL_S = 1.0
REBIND_DELAY_S = 1.0
# packets within this long mean the game is sending, and say which kind
ARRIVING_NS = 3_000_000_000
# with nothing arriving, each kind is asked for alone for this many heartbeats in turn
TURN = 3
# while asking a fallback stream to change over, no packet for this long means it is stopping
FALTERING_NS = 250_000_000


def asked_for(environ=os.environ) -> dict:
    """the packet the tools ask the game for: the longest, and the shortest until that arrives.

    GT7_PACKET names one kind to ask for and nothing else, should the game
    ever take badly to being asked for two.
    """
    named = KINDS_BY_NAME.get(environ.get("GT7_PACKET", ""))
    if named is not None:
        return {"kind": named}
    return {"kind": KIND_C, "fallback": KIND_A}


class _Protocol(asyncio.DatagramProtocol):
    def __init__(self, receiver: "TelemetryReceiver"):
        self._receiver = receiver

    def datagram_received(self, data, addr):
        self._receiver._on_datagram(data, addr)

    def error_received(self, exc):
        self._receiver._on_socket_error(exc)

    def connection_lost(self, exc):
        self._receiver._on_connection_lost(exc)


class TelemetryReceiver:
    def __init__(
        self,
        console_ip: str,
        pipeline: TelemetryPipeline,
        kind: PacketKind = KIND_A,
        fallback: PacketKind | None = None,
        bind_host: str = "0.0.0.0",
        telemetry_port: int = TELEMETRY_PORT,
        heartbeat_port: int = HEARTBEAT_PORT,
        heartbeat_interval_s: float = HEARTBEAT_INTERVAL_S,
        rebind_delay_s: float = REBIND_DELAY_S,
        on_datagram: Callable[[bytes, int], None] | None = None,
        clock_ns: Callable[[], int] = time.monotonic_ns,
        relayed: bool = False,
    ):
        # relayed: another program on this computer holds the game's port, asks the console
        # for telemetry itself and passes each packet on to telemetry_port. nothing is asked
        # of the console from here, and a packet is taken from whoever sends it
        self.relayed = relayed
        self.console_ip = console_ip
        self.pipeline = pipeline
        self.kind = kind
        self.fallback = None if fallback is kind else fallback
        self.bind_host = bind_host
        self.telemetry_port = telemetry_port
        self.heartbeat_port = heartbeat_port
        self.heartbeat_interval_s = heartbeat_interval_s
        self.rebind_delay_s = rebind_delay_s
        self.on_datagram = on_datagram
        self.clock_ns = clock_ns

        self.heartbeats_sent = 0
        self.ignored_sources = 0
        self.socket_errors = 0
        self.handler_errors = 0
        self.binds = 0
        self.last_error: str | None = None
        # another program holds the port, which is not the same as a network that is down
        self.port_taken = False
        self.local_port: int | None = None
        # the size of the last datagram from the console, which says what kind it is sending
        self.receiving_size: int | None = None
        self._received_ns: int | None = None
        self._silent_beats = 0
        # heartbeats spent asking a stream of the fallback kind to change over; None once settled
        self._change_beats: int | None = 0
        self.asked: PacketKind | None = None

        self._transport: asyncio.DatagramTransport | None = None
        self._wake: asyncio.Event | None = None
        self._stopping = False
        self._lost = False

    def status(self) -> LinkStatus:
        return link_status(self.pipeline.state.latest_received_ns, self.clock_ns())

    def stop(self) -> None:
        self._stopping = True
        if self._wake is not None:
            self._wake.set()

    async def run(self) -> None:
        """receive until stop() is called. rebinds the socket if it is lost."""
        loop = asyncio.get_running_loop()
        self._wake = asyncio.Event()
        # stop() may have been called before this began to run: it still holds

        while not self._stopping:
            self._lost = False
            try:
                transport, _ = await loop.create_datagram_endpoint(
                    lambda: _Protocol(self),
                    local_addr=(self.bind_host, self.telemetry_port),
                )
            except OSError as exc:
                self._on_socket_error(exc)
                self.port_taken = exc.errno == errno.EADDRINUSE or getattr(exc, "winerror", None) == 10048
                await self._sleep(self.rebind_delay_s)
                continue

            self.port_taken = False
            self._transport = transport
            self.local_port = transport.get_extra_info("sockname")[1]
            self.binds += 1
            try:
                while not self._stopping and not self._lost:
                    if not self.relayed:
                        self._send_heartbeat()
                    await self._sleep(self.heartbeat_interval_s)
            finally:
                transport.close()
                self._transport = None
                self.local_port = None

    async def _sleep(self, seconds: float) -> None:
        self._wake.clear()
        if self._stopping or self._lost:
            return
        try:
            await asyncio.wait_for(self._wake.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            pass

    def _send_heartbeat(self) -> None:
        self.asked = self.asking()
        self._transport.sendto(self.asked.heartbeat, (self.console_ip, self.heartbeat_port))
        self.heartbeats_sent += 1

    def asking(self) -> PacketKind:
        """the kind the next heartbeat asks for."""
        if self.fallback is None:
            return self.kind
        since = None if self._received_ns is None else self.clock_ns() - self._received_ns
        if since is None or since >= ARRIVING_NS:
            # nothing arriving: each kind in turn, and a stream that then begins may be tried once
            turn = (self._silent_beats // TURN) % 2
            self._silent_beats += 1
            self._change_beats = 0
            return self.fallback if turn else self.kind
        self._silent_beats = 0
        if self.receiving_size != self.fallback.size:
            return self.kind
        if self._change_beats is None:
            return self.fallback
        if self._change_beats >= TURN or (self._change_beats and since > FALTERING_NS):
            # it carried on unchanged, or it is stopping: keep what there is
            self._change_beats = None
            return self.fallback
        self._change_beats += 1
        return self.kind

    def _on_datagram(self, data: bytes, addr) -> None:
        if not self.relayed and addr[0] != self.console_ip:
            self.ignored_sources += 1
            return
        now_ns = self.clock_ns()
        self.receiving_size = len(data)
        self._received_ns = now_ns
        # a failing listener must not stop reception or each other, but it must be visible
        if self.on_datagram is not None:
            try:
                self.on_datagram(data, now_ns)
            except Exception as exc:
                self.handler_errors += 1
                self.last_error = repr(exc)
        try:
            self.pipeline.feed(data, now_ns)
        except Exception as exc:
            self.handler_errors += 1
            self.last_error = repr(exc)

    def _on_socket_error(self, exc: Exception) -> None:
        self.socket_errors += 1
        self.last_error = repr(exc)

    def _on_connection_lost(self, exc: Exception | None) -> None:
        if exc is not None:
            self._on_socket_error(exc)
        self._lost = True
        if self._wake is not None:
            self._wake.set()
