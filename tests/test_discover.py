"""console discovery against fake consoles on the loopback interface.

the replies are shaped as the sources in docs/telemetry-protocol.md describe
them. none was captured from a real console.
"""

import asyncio
import functools
import socket

import pytest

from builders import build_datagram
from gt7endurance.telemetry import discover
from gt7endurance.telemetry.discover import Console, Search, parse_reply, search
from gt7endurance.telemetry.protocol import KIND_A, KIND_C

ON = (b"HTTP/1.1 200 Ok\nhost-id:0123456789AB\nhost-type:PS5\nhost-name:PS5-824\n"
      b"host-request-port:997\ndevice-discovery-protocol-version:00030010\n"
      b"system-version:07020001\nrunning-app-name:Gran Turismo 7: Spec II\n"
      b"running-app-titleid:PPSA01316\n")
REST = (b"HTTP/1.1 620 Server Standby\nhost-id:0123456789AB\nhost-type:PS5\n"
        b"host-name:PS5-824\nhost-request-port:997\n")


def test_a_reply_from_a_console_that_is_on():
    fields = parse_reply(ON)
    assert fields["status"] == 200
    assert (fields["host-name"], fields["host-type"]) == ("PS5-824", "PS5")
    # a colon inside a value is part of the value
    assert fields["running-app-name"] == "Gran Turismo 7: Spec II"


def test_a_reply_from_a_console_in_rest_mode():
    fields = parse_reply(REST)
    assert fields["status"] == 620 and "running-app-name" not in fields


@pytest.mark.parametrize("datagram", [
    discover.SEARCH,                     # another machine's search, heard by broadcast
    b"",
    b"\xff\xfe\x00 not text",
    b"NOTIFY * HTTP/1.1\nHOST: 239.255.255.250:1900\n",
    b"HTTP/2 200\nhost-name:x\n",
])
def test_anything_else_is_not_a_reply(datagram):
    assert parse_reply(datagram) is None


def test_the_search_message_is_the_documented_one():
    assert discover.SEARCH == b"SRCH * HTTP/1.1\ndevice-discovery-protocol-version:00030010\n"
    assert discover.DDP_PORTS == {"PS5": 9302, "PS4": 987}
    assert discover.DDP_LOCAL_PORT == 9303


def in_loop(test):
    """run an async test in an event loop of its own."""
    @functools.wraps(test)
    def wrapper():
        asyncio.run(test())
    return wrapper


class FakeConsole(asyncio.DatagramProtocol):
    """answers a discovery search, and a heartbeat with telemetry when the game is running."""

    def __init__(self, reply=ON, game=True, telemetry_port=None, answers=b"A"):
        self.reply, self.game, self.telemetry_port = reply, game, telemetry_port
        self.searches = self.heartbeats = 0
        self.search_from = None
        # the heartbeats this game answers, and every one it was sent
        self.answers, self.asked = answers, []

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        if data == discover.SEARCH:
            self.searches += 1
            self.search_from = addr[1]
            if self.reply is not None:
                self.transport.sendto(self.reply, addr)
        elif data in (b"A", b"C"):
            self.asked.append(data)
            if data not in self.answers:
                return
            self.heartbeats += 1
            if self.game:
                # telemetry goes to the fixed port on the machine that sent the heartbeat
                kind = KIND_C if data == b"C" else KIND_A
                self.transport.sendto(build_datagram(kind, packet_id=self.heartbeats),
                                      (addr[0], self.telemetry_port))


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def run_search(console, address="127.0.0.1", **options):
    """one fake console listening on one port for both questions, as loopback allows."""
    loop = asyncio.get_running_loop()
    telemetry_port = options.pop("telemetry_port", free_port())
    console.telemetry_port = telemetry_port
    transport, _ = await loop.create_datagram_endpoint(lambda: console, local_addr=(address, 0))
    port = transport.get_extra_info("sockname")[1]
    try:
        return await search(seconds=0.3, targets=(address,), ddp_ports=(port,), heartbeat_port=port,
                            telemetry_port=telemetry_port, ddp_local_port=free_port(), **options)
    finally:
        transport.close()


@in_loop
async def test_a_console_running_the_game_is_found_and_picked():
    console = FakeConsole()
    result = await run_search(console)
    assert result.consoles == (Console("127.0.0.1", "PS5-824", "PS5", "on",
                                       "Gran Turismo 7: Spec II", telemetry=True,
                                       id="0123456789AB"),)
    assert result.pick.address == "127.0.0.1" and result.notes == ()
    assert console.searches >= 1 and console.heartbeats >= 1
    assert result.as_dict()["pick"] == "127.0.0.1"
    assert result.consoles[0].describe() == "PS5-824 at 127.0.0.1: sending GT7 telemetry"
    # this game answers only the short packet: the long one was asked for first, then that
    assert console.asked[0] == b"C" and console.asked[-1] == b"A"
    assert console.asked == sorted(console.asked, reverse=True)


@in_loop
async def test_a_game_that_sends_the_long_packet_is_never_asked_for_the_short_one():
    """so the stream the tracker finds running when it takes over is the one it wants."""
    console = FakeConsole(answers=b"AC")
    result = await run_search(console)
    assert result.consoles[0].telemetry is True
    assert len(console.asked) >= 3 and set(console.asked) == {b"C"}
    # told to ask for one kind only, it asks for nothing else
    console = FakeConsole(answers=b"AC")
    await run_search(console, ask={"kind": KIND_A})
    assert set(console.asked) == {b"A"}


@in_loop
async def test_a_console_without_the_game_is_found_and_says_so():
    result = await run_search(FakeConsole(game=False))
    (console,) = result.consoles
    assert (console.power, console.telemetry) == ("on", False)
    # the only console there is still the one to use
    assert result.pick == console
    assert console.describe() == "PS5-824 at 127.0.0.1: on, no GT7 telemetry"


@in_loop
async def test_a_console_in_rest_mode_is_found():
    result = await run_search(FakeConsole(reply=REST, game=False))
    assert (result.consoles[0].power, result.consoles[0].id) == ("rest mode", "0123456789AB")


@in_loop
async def test_telemetry_alone_finds_a_console_that_does_not_answer_the_search():
    result = await run_search(FakeConsole(reply=None))
    assert result.consoles == (Console("127.0.0.1", telemetry=True),)
    assert result.pick is not None
    assert result.consoles[0].describe() == "a console at 127.0.0.1: sending GT7 telemetry"


@in_loop
async def test_nothing_on_the_network_gives_nothing():
    result = await search(seconds=0.2, targets=("127.0.0.1",), ddp_ports=(free_port(),),
                          heartbeat_port=free_port(), telemetry_port=free_port(),
                          ddp_local_port=free_port())
    assert result.consoles == () and result.pick is None


@in_loop
async def test_a_packet_that_is_not_gt7_telemetry_does_not_count():
    class Impostor(FakeConsole):
        def datagram_received(self, data, addr):
            if data == b"A":
                self.transport.sendto(b"\x00" * 296, (addr[0], self.telemetry_port))

    assert (await run_search(Impostor())).consoles == ()


@in_loop
async def test_a_tracker_holding_the_telemetry_port_leaves_the_search_working():
    port = free_port()
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as holder:
        holder.bind(("0.0.0.0", port))
        result = await run_search(FakeConsole(), telemetry_port=port)
    (console,) = result.consoles
    assert console.name == "PS5-824" and not console.telemetry
    assert len(result.notes) == 1 and f"port {port} is in use" in result.notes[0]


@in_loop
async def test_the_heartbeat_is_not_sent_when_told_not_to():
    console = FakeConsole()
    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(lambda: console, local_addr=("127.0.0.1", 0))
    port = transport.get_extra_info("sockname")[1]
    try:
        result = await search(seconds=0.2, targets=("127.0.0.1",), ddp_ports=(port,),
                              heartbeat_port=port, telemetry_port=None, ddp_local_port=free_port())
    finally:
        transport.close()
    assert console.heartbeats == 0 and result.notes == ()
    assert result.consoles[0].name == "PS5-824"


@in_loop
async def test_the_search_is_sent_from_the_port_a_ps5_answers():
    console = FakeConsole()
    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(lambda: console, local_addr=("127.0.0.1", 0))
    port, local = transport.get_extra_info("sockname")[1], free_port()
    try:
        await search(seconds=0.1, targets=("127.0.0.1",), ddp_ports=(port,), heartbeat_port=port,
                     telemetry_port=None, ddp_local_port=local)
        assert console.search_from == local
        # with that port taken the search still goes out, and says a ps5 may not answer
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as holder:
            holder.bind(("0.0.0.0", local))
            result = await search(seconds=0.1, targets=("127.0.0.1",), ddp_ports=(port,),
                                  heartbeat_port=port, telemetry_port=None, ddp_local_port=local)
        assert result.consoles and "a PS5 may not answer" in result.notes[0]
    finally:
        transport.close()


@in_loop
async def test_an_address_that_cannot_be_sent_to_is_a_note_not_a_failure():
    result = await search(seconds=0.1, targets=("0.0.0.1",), also=("127.0.0.1",),
                          ddp_ports=(free_port(),), heartbeat_port=free_port(),
                          telemetry_port=free_port(), ddp_local_port=free_port())
    assert result.consoles == ()
    assert all(note.startswith("could not send to") for note in result.notes)


def test_which_console_is_used_without_asking():
    game = Console("10.0.0.5", "PS5-824", "PS5", "on", telemetry=True)
    idle = Console("10.0.0.6", "PS5-111", "PS5", "on")
    resting = Console("10.0.0.7", "PS4-222", "PS4", "rest mode")
    assert Search((game, idle, resting)).pick == game
    assert Search((idle,)).pick == idle
    # two that could be the one, with nothing to choose between them
    assert Search((idle, resting)).pick is None
    assert Search((game, Console("10.0.0.8", telemetry=True))).pick is None
    assert Search(()).pick is None


def test_find_address_for_the_terminal_tools(monkeypatch):
    said = []
    one = Search((Console("10.0.0.5", "PS5-824", "PS5", "on", telemetry=True),), ("a note",))

    async def found(also=()):
        return one

    monkeypatch.setattr(discover, "search", found)
    assert discover.find_address(say=said.append) == "10.0.0.5"
    assert said[1:] == ["  note: a note", "  PS5-824 at 10.0.0.5: sending GT7 telemetry"]

    async def nothing(also=()):
        return Search(())

    monkeypatch.setattr(discover, "search", nothing)
    with pytest.raises(SystemExit, match="no console answered"):
        discover.find_address(say=said.append)
