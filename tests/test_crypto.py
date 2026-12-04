import json
from pathlib import Path

import pytest
from Crypto.Cipher import Salsa20

from builders import build_datagram, build_plain
from gt7endurance.telemetry import crypto
from gt7endurance.telemetry.protocol import KEY, KIND_A, KIND_B, KIND_TILDE, KINDS, MAGIC

FIXTURES = Path(__file__).parent / "fixtures"
PARITY_PACKETS = json.loads((FIXTURES / "race_engineer_parity_packets.json").read_text())
PARITY_SALSA = json.loads((FIXTURES / "race_engineer_parity_salsa20.json").read_text())

# published salsa20/20 keystream for an all-zero 256-bit key and all-zero iv
ZERO_KEY_KEYSTREAM = bytes.fromhex(
    "9A97F65B9B4C721B960A672145FCA8D4E32E67F9111EA979CE9C4826806AEEE6"
    "3DE9C0DA2BD7F91EBCB2639BF989C6251B29BF38D39A9BDCE7C55F4B2AC12A39"
)


def test_cipher_matches_published_salsa20_vector():
    assert Salsa20.new(key=bytes(32), nonce=bytes(8)).encrypt(bytes(64)) == ZERO_KEY_KEYSTREAM


def test_key_is_first_32_bytes_of_the_documented_string():
    assert KEY == b"Simulator Interface Packet GT7 v"
    assert KEY.hex() == PARITY_SALSA["key_hex"] == PARITY_PACKETS["key_hex"]


@pytest.mark.parametrize("vector", PARITY_SALSA["raw"])
def test_keystream_matches_independent_implementation(vector):
    nonce = bytes.fromhex(vector["nonce_hex"])
    expected = bytes.fromhex(vector["keystream_hex"])
    assert Salsa20.new(key=KEY, nonce=nonce).encrypt(bytes(len(expected))) == expected


def test_nonce_is_masked_seed_then_seed_little_endian():
    assert crypto.nonce_for(0xCAFEBABE, KIND_A).hex() == "11045314bebafeca"
    assert crypto.nonce_for(0xCAFEBABE, KIND_A).hex() == PARITY_SALSA["raw"][2]["nonce_hex"]
    assert crypto.nonce_for(0, KIND_A) == bytes.fromhex("afbeadde00000000")
    assert crypto.nonce_for(0, KIND_B) == bytes.fromhex("efbeadde00000000")
    assert crypto.nonce_for(0, KIND_TILDE) == bytes.fromhex("4fbbfa5500000000")


@pytest.mark.parametrize("case", PARITY_PACKETS["cases"])
def test_decrypts_reference_ciphertexts(case):
    datagram = bytes.fromhex(case["cipher_hex"])
    assert int.from_bytes(datagram[0x40:0x44], "little") == case["iv1"]

    kind, plain = crypto.decrypt(datagram)

    assert kind is KIND_A
    assert len(plain) == 296
    assert int.from_bytes(plain[:4], "little") == MAGIC == PARITY_PACKETS["magic"]


def test_rejects_reference_corrupted_ciphertext():
    with pytest.raises(crypto.DecryptError) as error:
        crypto.decrypt(bytes.fromhex(PARITY_PACKETS["reject_hex"]))
    assert error.value.reason == crypto.BAD_MAGIC


@pytest.mark.parametrize("kind", KINDS, ids=lambda kind: kind.name)
def test_round_trip_for_each_packet_kind(kind):
    plain = build_plain(kind, packet_id=77)
    datagram = crypto.encrypt(plain, 0x0BADF00D)

    assert len(datagram) == kind.size
    assert datagram != plain
    decoded_kind, decoded = crypto.decrypt(datagram)
    assert decoded_kind is kind
    # the iv seed overwrites four bytes of ciphertext, so those four differ
    assert decoded[:0x40] == plain[:0x40]
    assert decoded[0x44:] == plain[0x44:]


def test_seed_is_read_from_the_datagram_not_assumed():
    first = build_datagram(iv_seed=1)
    second = build_datagram(iv_seed=2)
    assert first != second
    assert crypto.decrypt(first)[1][:0x40] == crypto.decrypt(second)[1][:0x40]


@pytest.mark.parametrize("length", [0, 1, 0x40, 295, 297, 315, 317, 343, 345, 367, 369, 4096])
def test_rejects_unsupported_lengths(length):
    with pytest.raises(crypto.DecryptError) as error:
        crypto.decrypt(bytes(length))
    assert error.value.reason == crypto.UNSUPPORTED_LENGTH


@pytest.mark.parametrize("kind", KINDS, ids=lambda kind: kind.name)
def test_rejects_garbage_of_a_valid_length(kind):
    for garbage in (bytes(kind.size), bytes(i % 251 for i in range(kind.size))):
        with pytest.raises(crypto.DecryptError) as error:
            crypto.decrypt(garbage)
        assert error.value.reason == crypto.BAD_MAGIC


def test_mask_depends_on_length():
    # an "A" ciphertext padded to the "B" length is decrypted with the "B" mask and fails
    padded = build_datagram(KIND_A) + bytes(KIND_B.size - KIND_A.size)
    with pytest.raises(crypto.DecryptError) as error:
        crypto.decrypt(padded)
    assert error.value.reason == crypto.BAD_MAGIC


def test_corrupted_seed_fails_the_magic_check():
    datagram = bytearray(build_datagram())
    datagram[0x40] ^= 0x01
    with pytest.raises(crypto.DecryptError):
        crypto.decrypt(bytes(datagram))


def test_input_is_not_modified():
    datagram = bytearray(build_datagram())
    before = bytes(datagram)
    crypto.decrypt(datagram)
    assert bytes(datagram) == before
