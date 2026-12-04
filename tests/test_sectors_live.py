"""the rest of the sector work: packets, the live session, the delta, and its tools."""

import csv
import struct
from pathlib import Path

import pytest
from Crypto.Cipher import Salsa20

from builders import build_datagram
from gt7endurance.sectors import packet as sector_packet
from gt7endurance.sectors.live import LiveSession
from gt7endurance.tools import sector_capture
from gt7endurance.tools.sector_check import frame_from_row

CALIBRATION = Path(__file__).parent.parent / "calibration"


def rows_of(folder):
    (path,) = (CALIBRATION / folder).glob("*.csv")
    with open(path) as f:
        return sorted((r for r in csv.DictReader(f) if r.get("x")),
                      key=lambda r: int(r["packet_id"]))


def drive(rows):
    live = LiveSession("0.0.0.0")
    clock = 0.0
    for row in rows:
        clock += 1 / 60.0
        live.feed(frame_from_row(row), now=clock)
    return live


def packet_of(length, xor):
    """a packet of one of the game's four lengths: 198 km/h, rear wheels spinning 12%."""
    plain = bytearray(length)
    plain[0:4] = (0x47375330).to_bytes(4, "little")
    struct.pack_into("<f", plain, 0x4C, 55.0)
    struct.pack_into("<h", plain, 0x74, 3)
    struct.pack_into("<i", plain, 0x124, 1234)
    for offset in (0xB4, 0xB8, 0xBC, 0xC0):
        struct.pack_into("<f", plain, offset, 0.33)
    for offset in (0xA4, 0xA8):
        struct.pack_into("<f", plain, offset, 55.0 / 0.33)
    for offset in (0xAC, 0xB0):
        struct.pack_into("<f", plain, offset, 55.0 * 1.12 / 0.33)
    if length >= 0x160:
        struct.pack_into("<i", plain, 0x15C, 41500)
    seed = 0x0BADF00D
    nonce = (seed ^ xor).to_bytes(4, "little") + seed.to_bytes(4, "little")
    sent = bytearray(Salsa20.new(key=sector_packet.KEY, nonce=nonce).encrypt(bytes(plain)))
    sent[0x40:0x44] = seed.to_bytes(4, "little")
    return bytes(sent)


@pytest.mark.parametrize("length, xor, name", [
    (296, 0xDEADBEAF, "A"), (316, 0xDEADBEEF, "B"), (344, 0x55FABB4F, "~"),
    (368, 0xDEADBEEF, "C")])
def test_all_four_packet_lengths_are_read(length, xor, name):
    frame = sector_packet.decode(packet_of(length, xor))
    assert (frame.layout, frame.lap, round(frame.speed_kmh), frame.car_id) == (name, 3, 198, 1234)
    assert frame.slip_ratio[0] == pytest.approx(0.0, abs=0.01)
    assert frame.slip_ratio[2] == pytest.approx(0.12, abs=0.01)
    # only the longest carries the lap clock
    assert frame.lap_time_s == (41.5 if length >= 0x160 else None)


def test_the_two_decoders_agree_with_the_trackers_own():
    """the tracker, the sector package and the capture tool each read the packet for themselves."""
    datagram = build_datagram(packet_id=777, lap_count=4, speed_mps=50.0, fuel_level=42.5,
                              position=(10.0, 2.0, -30.0), last_lap_raw=91_234)
    frame = sector_packet.decode(datagram)
    assert (frame.packet_id, frame.lap, frame.fuel_l, frame.last_lap_s) == (777, 4, 42.5, 91.234)
    assert (frame.x, frame.y, frame.z, round(frame.speed_kmh)) == (10.0, 2.0, -30.0, 180)

    row = sector_capture.parse(sector_capture.decrypt(datagram))
    assert (row["packet_id"], row["lap"], row["fuel"]) == (777, 4, 42.5)
    assert (row["x"], row["z"], row["last_lap_s"]) == (10.0, -30.0, 91.234)
    assert sector_capture.decrypt(b"x" * 296) is None


def test_times_are_read_as_the_game_shows_them():
    assert sector_capture.to_seconds("1:28.412") == pytest.approx(88.412)
    assert sector_capture.to_seconds("58.412") == pytest.approx(58.412)
    assert sector_capture.to_seconds("") is None
    assert sector_capture.sector_count("Daytona Road Course")[0] == 5
    assert sector_capture.sector_count("Nurburgring 24h")[0] == 16
    assert sector_capture.sector_count("Trial Mountain Circuit")[0] == 3


@pytest.mark.parametrize("folder, name, sectors", [
    ("trial_mountain_circuit", "Trial Mountain Circuit", 3),
    ("daytona_road_course", "Daytona Road Course", 5),
    ("northern_isle_speedway", "Northern Isle Speedway", 2),
    ("watkins_glen_long_course", "Watkins Glen Long Course", 4),
])
def test_a_recording_driven_through_the_live_session_names_the_track_and_times_the_lap(
        folder, name, sectors):
    live = drive(rows_of(folder))
    state = live.snapshot()
    assert (state["track"], state["sectors"]) == (name, sectors)
    assert live.timer.laps and state["packets"] > 500
    assert state["sector"] in range(1, sectors + 1)
    assert 0.0 <= state["lap_frac"] <= 1.0 and state["off_line_m"] < 15.0
    assert len(state["tyre_temp_c"]) == 4


def test_a_lap_the_game_threw_away_sets_no_best_and_becomes_no_reference():
    """the game stops its lap clock for a lap it invalidates, but goes on sending position."""
    rows = rows_of("daytona_road_course")
    low, high = int(len(rows) * 0.88), int(len(rows) * 0.98)
    for row in rows[low:high]:
        row["lap_time_s"] = ""
    # nor does it report a time for that lap afterwards
    for row in rows[low:]:
        row["last_lap_s"] = ""

    live = drive(rows)
    lap = live.timer.laps[-1]
    assert not lap.complete
    last = live.track.sectors
    if len(lap.sectors) == last:
        assert live.timer.best_sectors[last - 1] != lap.sectors[-1]
    assert live.delta.previous is None and live.delta.best is None
