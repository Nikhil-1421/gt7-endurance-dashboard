"""salsa20 handling for gt7 telemetry datagrams."""

from Crypto.Cipher import Salsa20

from .protocol import IV_OFFSET, KEY, KINDS_BY_SIZE, MAGIC, PacketKind

UNSUPPORTED_LENGTH = "unsupported_length"
BAD_MAGIC = "bad_magic"


class DecryptError(ValueError):
    def __init__(self, reason: str, detail: str):
        super().__init__(f"{reason}: {detail}")
        self.reason = reason


def nonce_for(iv_seed: int, kind: PacketKind) -> bytes:
    masked = (iv_seed ^ kind.iv_mask) & 0xFFFFFFFF
    return masked.to_bytes(4, "little") + iv_seed.to_bytes(4, "little")


def decrypt(datagram: bytes) -> tuple[PacketKind, bytes]:
    """return (kind, plaintext) or raise DecryptError. the input is not modified."""
    kind = KINDS_BY_SIZE.get(len(datagram))
    if kind is None:
        raise DecryptError(UNSUPPORTED_LENGTH, f"{len(datagram)} bytes")

    iv_seed = int.from_bytes(datagram[IV_OFFSET:IV_OFFSET + 4], "little")
    plain = Salsa20.new(key=KEY, nonce=nonce_for(iv_seed, kind)).decrypt(bytes(datagram))

    magic = int.from_bytes(plain[:4], "little")
    if magic != MAGIC:
        raise DecryptError(BAD_MAGIC, f"0x{magic:08X}")
    return kind, plain


def encrypt(plain: bytes, iv_seed: int) -> bytes:
    """inverse of decrypt, for the simulator and test fixtures only.

    the iv seed travels unencrypted at IV_OFFSET of the datagram.
    """
    kind = KINDS_BY_SIZE.get(len(plain))
    if kind is None:
        raise ValueError(f"unsupported plaintext length: {len(plain)}")

    cipher = bytearray(Salsa20.new(key=KEY, nonce=nonce_for(iv_seed, kind)).encrypt(bytes(plain)))
    cipher[IV_OFFSET:IV_OFFSET + 4] = iv_seed.to_bytes(4, "little")
    return bytes(cipher)
