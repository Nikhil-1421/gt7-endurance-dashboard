"""find the playstation on the local network, so its address need not be typed.

two questions are sent at once and the answers merged by address:

- sony's device discovery protocol. a ps4 or ps5 that is on or in rest mode
  answers with its name, whether or not the game is open;
- the gt7 heartbeat, sent to the broadcast address. a console with the game
  running answers with telemetry, which is the proof that tracking will work.

nothing here is needed to track: it only saves typing an address. both
questions reach only consoles on the same network as this machine. the source
of each constant is given in docs/telemetry-protocol.md.
"""

import asyncio
import errno
import re
import socket
import sys
from dataclasses import asdict, dataclass

from gt7endurance.telemetry.crypto import DecryptError, decrypt
from gt7endurance.telemetry.protocol import HEARTBEAT_PORT, TELEMETRY_PORT
from gt7endurance.telemetry.receiver import asked_for

BROADCAST = "255.255.255.255"
DDP_PORTS = {"PS5": 9302, "PS4": 987}
# a ps5 is reported to answer only a search sent from this port
DDP_LOCAL_PORT = 9303
DDP_VERSION = "00030010"
SEARCH = f"SRCH * HTTP/1.1\ndevice-discovery-protocol-version:{DDP_VERSION}\n".encode()
POWER = {200: "on", 620: "rest mode"}
SEARCH_SECONDS = 2.0
RESEND_SECONDS = 0.5

_STATUS_LINE = re.compile(r"HTTP/1\.1 (\d{3})\b")


@dataclass(frozen=True)
class Console:
    address: str
    name: str | None = None
    # "PS5" or "PS4"
    kind: str | None = None
    # "on" or "rest mode"; None when the console answered with telemetry only
    power: str | None = None
    # what the console says it is running, when it says
    app: str | None = None
    # a valid gt7 packet came from this address
    telemetry: bool = False
    # the console's own identifier, the same wherever its address moves to
    id: str | None = None

    def as_dict(self) -> dict:
        return asdict(self)

    def describe(self) -> str:
        what = self.name or self.kind or "a console"
        if self.name and self.kind and self.kind not in self.name:
            what = f"{self.name} ({self.kind})"
        state = "sending GT7 telemetry" if self.telemetry else \
            f"{self.power}, no GT7 telemetry" if self.power else "no GT7 telemetry"
        return f"{what} at {self.address}: {state}"


@dataclass(frozen=True)
class Search:
    consoles: tuple[Console, ...]
    # what could not be tried, in words
    notes: tuple[str, ...] = ()

    @property
    def pick(self) -> Console | None:
        """the console to use without asking, or None when there is none or a choice to make."""
        sending = [c for c in self.consoles if c.telemetry]
        if len(sending) == 1:
            return sending[0]
        if not sending and len(self.consoles) == 1:
            return self.consoles[0]
        return None

    def as_dict(self) -> dict:
        pick = self.pick
        return {"consoles": [c.as_dict() for c in self.consoles], "notes": list(self.notes),
                "pick": None if pick is None else pick.address}


def parse_reply(datagram: bytes) -> dict | None:
    """the fields of a discovery reply, or None for anything else."""
    try:
        lines = datagram.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        return None
    status = _STATUS_LINE.match(lines[0].strip()) if lines else None
    if status is None:
        return None
    fields = {"status": int(status.group(1))}
    for line in lines[1:]:
        key, colon, value = line.partition(":")
        if colon and key.strip():
            fields[key.strip().lower()] = value.strip()
    return fields


def is_telemetry(datagram: bytes) -> bool:
    try:
        decrypt(datagram)
    except DecryptError:
        return False
    return True


class _Listener(asyncio.DatagramProtocol):
    def __init__(self):
        self.received = []

    def datagram_received(self, data, addr):
        self.received.append((data, addr[0]))

    def error_received(self, exc):
        pass


def _bound(port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.setblocking(False)
        sock.bind(("0.0.0.0", port))
    except OSError:
        sock.close()
        raise
    return sock


async def search(
    seconds: float = SEARCH_SECONDS,
    also: tuple[str, ...] = (),
    targets: tuple[str, ...] = (BROADCAST,),
    ddp_ports: tuple[int, ...] = tuple(DDP_PORTS.values()),
    heartbeat_port: int = HEARTBEAT_PORT,
    telemetry_port: int | None = TELEMETRY_PORT,
    ddp_local_port: int = DDP_LOCAL_PORT,
    ask: dict | None = None,
) -> Search:
    """ask the network which consoles are there. `also` are addresses to ask directly as well.

    with telemetry_port None the gt7 heartbeat is not sent, for when a tracker
    already holds that port.

    the heartbeat asks for the packet the tracker will want, so that the stream
    it finds running when it takes over is already of that kind. for the
    second half of the search, if no telemetry has come, it asks for the
    fallback instead, for a game that does not answer the first.
    """
    ask = asked_for() if ask is None else ask
    loop = asyncio.get_running_loop()
    notes = []

    try:
        ddp_sock = _bound(ddp_local_port)
    except OSError:
        ddp_sock = _bound(0)
        notes.append(f"port {ddp_local_port} is in use, so a PS5 may not answer the search")
    game_sock = None
    if telemetry_port is not None:
        try:
            game_sock = _bound(telemetry_port)
        except OSError:
            notes.append(f"port {telemetry_port} is in use, so consoles were not asked for "
                         "telemetry. Is a tracker already running?")

    ddp = _Listener()
    game = _Listener()
    transports = [(await loop.create_datagram_endpoint(lambda: ddp, sock=ddp_sock))[0]]
    if game_sock is not None:
        transports.append((await loop.create_datagram_endpoint(lambda: game, sock=game_sock))[0])

    refused = {}

    def send(sock: socket.socket, payload: bytes, target: str, port: int) -> None:
        try:
            sock.sendto(payload, (target, port))
        except OSError as error:
            refused[target] = error

    try:
        began = loop.time()
        deadline = began + seconds
        kind = ask["kind"]
        while True:
            if ask.get("fallback") and kind is ask["kind"] and loop.time() - began >= seconds / 2 \
                    and not any(is_telemetry(data) for data, _ in game.received):
                kind = ask["fallback"]
            for target in dict.fromkeys((*targets, *also)):
                for port in ddp_ports:
                    send(ddp_sock, SEARCH, target, port)
                if game_sock is not None:
                    send(game_sock, kind.heartbeat, target, heartbeat_port)
            left = deadline - loop.time()
            if left <= 0:
                break
            await asyncio.sleep(min(RESEND_SECONDS, seconds / 4, left))
    finally:
        for transport in transports:
            transport.close()
        # the ports are free again by the time this returns, for a tracker to take
        await asyncio.sleep(0)

    for target, error in refused.items():
        notes.append(f"could not send to {target}: {error.strerror or error}")
    if sys.platform == "darwin" and any(e.errno == errno.EHOSTUNREACH for e in refused.values()):
        # what a mac reports when the app has not been allowed onto the local network
        notes.append("macOS may be blocking this: allow Local Network for the app running "
                     "the search, under System Settings > Privacy & Security")

    found: dict[str, dict] = {}
    for data, address in ddp.received:
        fields = parse_reply(data)
        if fields is not None:
            found.setdefault(address, {}).update(
                name=fields.get("host-name"), kind=fields.get("host-type"),
                power=POWER.get(fields["status"]), app=fields.get("running-app-name"),
                id=fields.get("host-id"))
    for data, address in game.received:
        if is_telemetry(data):
            found.setdefault(address, {})["telemetry"] = True

    consoles = [Console(address, **fields) for address, fields in found.items()]
    consoles.sort(key=lambda c: (not c.telemetry, c.power != "on", c.name or "", c.address))
    return Search(tuple(consoles), tuple(notes))


def find_address(also: tuple[str, ...] = (), say=print) -> str:
    """the one console to use, for the terminal tools. exits with what was found otherwise."""
    say("looking for a PlayStation on this network…")
    result = asyncio.run(search(also=also))
    for note in result.notes:
        say(f"  note: {note}")
    for console in result.consoles:
        say(f"  {console.describe()}")
    pick = result.pick
    if pick is None:
        raise SystemExit(
            "more than one console answered: give the address of the one to use" if result.consoles
            else "no console answered. Is the PS5 on, and on the same network as this machine? "
                 "Its address is under Settings > Network > Connection Status > "
                 "View Connection Status.")
    return pick.address
