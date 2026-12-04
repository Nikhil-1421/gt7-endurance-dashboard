"""a recording kept small enough to live with the tests.

a whole race is tens of thousands of packets, and encrypted packets do not
compress. so the packets are kept decrypted, laid out a byte position at a
time, each byte as its change from the packet before, and compressed. nothing
is dropped: unpacking gives back every packet exactly, and encrypt() makes
each one a datagram again.
"""

import lzma
import struct

from gt7endurance.telemetry import crypto

_HEAD = struct.Struct("<4sII")
MAGIC = b"GT7P"


def pack(plains: list[bytes]) -> bytes:
    count, size = len(plains), len(plains[0])
    if any(len(plain) != size for plain in plains):
        raise ValueError("every packet has to be the same length")
    columns = bytearray()
    for position in range(size):
        column = bytes(plain[position] for plain in plains)
        columns += bytes((column[k] - column[k - 1]) & 0xFF if k else column[0]
                         for k in range(count))
    return _HEAD.pack(MAGIC, count, size) + lzma.compress(bytes(columns), preset=9)


def unpack(data: bytes) -> list[bytes]:
    magic, count, size = _HEAD.unpack_from(data)
    if magic != MAGIC:
        raise ValueError("not a packed recording")
    columns = lzma.decompress(data[_HEAD.size:])
    rows = [bytearray(size) for _ in range(count)]
    for position in range(size):
        value = 0
        for k, change in enumerate(columns[position * count:(position + 1) * count]):
            value = (value + change) & 0xFF
            rows[k][position] = value
    return [bytes(row) for row in rows]


def datagrams(path) -> list[bytes]:
    """the recording as the datagrams the game sent, give or take the encryption's seed."""
    with open(path, "rb") as f:
        return [crypto.encrypt(plain, 0x1000 + n) for n, plain in enumerate(unpack(f.read()))]
