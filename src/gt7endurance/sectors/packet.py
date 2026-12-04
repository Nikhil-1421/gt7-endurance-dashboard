"""
gt7 udp packet: decrypt and parse.

gt7 answers a heartbeat with one of four packet layouts, distinguished by
length. the dashboard asks for the longest ('C', 368 bytes) because only that
one carries the live in-progress lap time and the surface each tyre is on --
both of which the live delta and the tyre panel need.

    A 296  the original layout
    B 316  + wheel rotation, steering rate, sway/heave/surge
    ~ 344  + torque vectors, energy recovery
    C 368  + per-wheel surface type, live lap time, steering angle, category

the salsa20 iv is seeded from bytes 0x40..0x44 of the encrypted packet, xored
with a constant that differs per layout. getting that constant wrong yields
noise that fails the magic check, which is how we tell layouts apart safely.

no dependencies beyond pycryptodome, which the dashboard already requires.
"""

import struct
from dataclasses import dataclass, field

from Crypto.Cipher import Salsa20

KEY = b"Simulator Interface Packet GT7 ver 0.0"[:32]
MAGIC = 0x47375330

SEND_PORT = 33739
RECV_PORT = 33740

#: ask for the longest layout. gt7 falls back to a shorter one if it does not
#: understand the request, and parse() copes with whatever turns up.
HEARTBEAT = b"C"
#: cycled while hunting for a console that only answers an older request
HEARTBEAT_PROBES = (b"C", b"A", b"B", b"~")

_XOR = {296: 0xDEADBEAF, 344: 0x55FABB4F}
_XOR_DEFAULT = 0xDEADBEEF     # packets B and C

WHEELS = ("FL", "FR", "RL", "RR")


def decrypt(data):
    """returns the plaintext packet, or None if this is not one of ours."""
    if len(data) < 0x44:
        return None
    seed = int.from_bytes(data[0x40:0x44], "little")
    iv2 = seed ^ _XOR.get(len(data), _XOR_DEFAULT)
    iv = iv2.to_bytes(4, "little") + seed.to_bytes(4, "little")
    out = Salsa20.new(key=KEY, nonce=iv).decrypt(data)
    if int.from_bytes(out[0:4], "little") != MAGIC:
        return None
    return out


@dataclass
class Frame:
    """one telemetry packet, in units a human would use."""
    packet_id: int
    lap: int
    total_laps: int
    # 0x84/0x86 are the PRE-RACE grid or qualifying slot and the number of
    # cars at pre-race, per Nenkai's PDTools reference implementation. they
    # are not a live race position: gt7 sends nothing about the rest of the
    # field, so a live standing cannot be shown from this feed.
    prerace_position: int
    prerace_cars: int

    lap_time_s: float | None      # live, in-progress; None on short packets
    last_lap_s: float | None
    best_lap_s: float | None

    x: float
    y: float
    z: float
    speed_kmh: float
    rpm: float
    gear: int
    suggested_gear: int | None
    throttle: float               # 0..1
    brake: float                  # 0..1
    clutch: float

    fuel_l: float
    fuel_capacity_l: float
    oil_temp_c: float
    water_temp_c: float
    turbo_bar: float

    # per wheel, always FL FR RL RR
    tyre_temp_c: tuple
    tyre_radius_m: tuple
    tyre_rps: tuple               # rad/s
    suspension_m: tuple
    surface: tuple                # 'T' tarmac 'C' kerb 'D' dirt 'G' grass ...

    on_track: bool
    paused: bool
    in_gear: bool
    rev_limit: bool
    hand_brake: bool
    lights: bool
    tcs_active: bool
    asm_active: bool

    car_id: int
    car_category: str | None
    layout: str                   # 'A' | 'B' | '~' | 'C'
    raw_len: int

    @property
    def tyre_surface_kmh(self):
        """how fast each contact patch is moving over the road."""
        return tuple(3.6 * r * w for r, w in zip(self.tyre_radius_m, self.tyre_rps))

    @property
    def slip_ratio(self):
        """(tyre speed - car speed) / car speed, per wheel.

        positive is wheelspin, negative is locking. the single most useful
        tyre number gt7 actually gives us, and the thing that heats and wears
        a tyre faster than anything else."""
        v = max(self.speed_kmh, 1.0)
        return tuple((t - self.speed_kmh) / v for t in self.tyre_surface_kmh)


def _layout(n):
    return {296: "A", 316: "B", 344: "~", 368: "C"}.get(n, "?")


def parse(d):
    """turn a decrypted packet into a Frame. tolerates every layout."""
    n = len(d)
    f = lambda o: struct.unpack_from("<f", d, o)[0]
    i = lambda o: struct.unpack_from("<i", d, o)[0]
    h = lambda o: struct.unpack_from("<h", d, o)[0]
    b = lambda o: struct.unpack_from("<B", d, o)[0]

    gear_byte = b(0x90)
    sug = gear_byte >> 4
    flags = b(0x8E) | (b(0x8F) << 8)

    best, last = i(0x78), i(0x7C)
    cur = i(0x15C) if n >= 0x160 else -1

    if n >= 0x15C:
        surface = tuple(chr(b(0x158 + k)) if b(0x158 + k) else "" for k in range(4))
    else:
        surface = ("", "", "", "")

    category = None
    if n >= 0x170:
        category = "".join(chr(b(0x16C + k)) for k in range(4) if b(0x16C + k)) or None

    return Frame(
        packet_id=i(0x70),
        lap=h(0x74),
        total_laps=h(0x76),
        prerace_position=h(0x84),
        prerace_cars=h(0x86),
        lap_time_s=(cur / 1000.0) if cur > 0 else None,
        last_lap_s=(last / 1000.0) if last > 0 else None,
        best_lap_s=(best / 1000.0) if best > 0 else None,
        x=f(0x04), y=f(0x08), z=f(0x0C),
        speed_kmh=f(0x4C) * 3.6,
        rpm=f(0x3C),
        gear=gear_byte & 0x0F,
        suggested_gear=None if sug == 0x0F else sug,
        throttle=b(0x91) / 255.0,
        brake=b(0x92) / 255.0,
        clutch=f(0xF4),
        fuel_l=f(0x44),
        fuel_capacity_l=f(0x48),
        oil_temp_c=f(0x5C),
        water_temp_c=f(0x58),
        turbo_bar=f(0x50) - 1.0,
        tyre_temp_c=(f(0x60), f(0x64), f(0x68), f(0x6C)),
        tyre_radius_m=(f(0xB4), f(0xB8), f(0xBC), f(0xC0)),
        tyre_rps=(abs(f(0xA4)), abs(f(0xA8)), abs(f(0xAC)), abs(f(0xB0))),
        suspension_m=(f(0xC4), f(0xC8), f(0xCC), f(0xD0)),
        surface=surface,
        on_track=bool(flags & (1 << 0)),
        paused=bool(flags & (1 << 1)),
        in_gear=bool(flags & (1 << 3)),
        rev_limit=bool(flags & (1 << 5)),
        hand_brake=bool(flags & (1 << 6)),
        lights=bool(flags & (1 << 7)),
        tcs_active=bool(flags & (1 << 11)),
        asm_active=bool(flags & (1 << 10)),
        car_id=i(0x124),
        car_category=category,
        layout=_layout(n),
        raw_len=n,
    )


def decode(data):
    """decrypt and parse in one step. None if the datagram is not gt7's."""
    plain = decrypt(data)
    return parse(plain) if plain else None
