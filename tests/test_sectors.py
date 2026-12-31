"""the sector map against the calibration laps it was built from.

every layout in the map was calibrated from a lap recorded on a ps5, with the
sector times the game showed for it typed in afterwards. replaying those
recordings checks the whole chain against the game itself: where the car is
on the lap, where each boundary lies, the timing of each crossing and the
lap rolling over.
"""

import csv
import json
from functools import lru_cache
from pathlib import Path

import pytest

from gt7endurance.sectors.map import MAP_FILE, SectorMap, SectorTimer
from gt7endurance.telemetry.capture import CaptureReader
from gt7endurance.telemetry.crypto import decrypt
from gt7endurance.telemetry.packet import decode
from gt7endurance.tools.sector_build import build

ROOT = Path(__file__).parent.parent
CALIBRATION = ROOT / "calibration"
FIXTURES = Path(__file__).parent / "fixtures" / "captures"
FRAME_S = 1.0 / 60.0
SESSIONS = sorted(CALIBRATION.glob("*/*.json"))


@pytest.fixture(scope="module")
def sector_map():
    return SectorMap.load()


@lru_cache(maxsize=None)
def runs(path):
    """a recording split into unbroken runs: the lap clock going back starts a new one."""
    rows = []
    with open(path) as f:
        for r in csv.DictReader(f):
            if not r["lap_time_s"]:
                continue
            rows.append((int(r["packet_id"]), float(r["lap_time_s"]),
                         float(r["x"]), float(r["y"]), float(r["z"])))
    rows.sort()
    out, current = [], []
    for row in rows:
        if current and row[1] < current[-1][1]:
            out.append(current)
            current = []
        current.append(row)
    if current:
        out.append(current)
    return out


@lru_cache(maxsize=None)
def session(path):
    """a calibration session: its record, and the run that is the lap the game timed."""
    meta = json.loads(path.read_text())
    lap_time = min(meta["laps"].values())
    lap = max((run for run in runs(path.parent / meta["csv"])
               if len(run) > 50 and run[0][1] <= 0.2 and abs(run[-1][1] - lap_time) < 0.1),
              key=len)
    return meta, lap_time, lap


def middle_five_seconds(lap):
    middle = len(lap) // 2
    return [(x, y, z) for _, _, x, y, z in lap[middle:middle + 300]]


def test_every_recorded_layout_is_in_the_map(sector_map):
    assert len(SESSIONS) == len(sector_map) == 45
    assert {track.sectors for track in sector_map} == {2, 3, 4, 5, 6}


@pytest.mark.parametrize("path", SESSIONS, ids=lambda p: p.parent.name)
def test_replaying_a_calibration_lap_gives_the_sector_times_the_game_showed(sector_map, path):
    meta, lap_time, lap = session(path)
    track = sector_map.get(meta["track"])
    assert track is not None

    timer = SectorTimer(track)
    for _, lap_clock, x, y, z in lap:
        timer.update(lap_clock, x, y, z)
    # the packet after the line, which carries the game's own time for the lap
    _, _, x, y, z = lap[0]
    timer.update(FRAME_S, x, y, z, last_lap_s=lap_time)

    (done,) = timer.laps
    assert done.complete and len(done.sectors) == len(meta["sector_times"]) == track.sectors
    # a packet is 16.7 ms: every split lands within a third of one
    assert done.sectors == pytest.approx(meta["sector_times"], abs=0.006)
    assert sum(done.sectors) == pytest.approx(lap_time, abs=0.001)


def test_attempts_that_were_abandoned_stay_on_the_reference_line(sector_map):
    """laps that went into no map: the retries before each flying lap."""
    attempts = 0
    for path in SESSIONS:
        meta, lap_time, _ = session(path)
        track = sector_map.get(meta["track"])
        for run in runs(path.parent / meta["csv"]):
            if len(run) < 120 or abs(run[-1][1] - lap_time) < 0.1:
                continue
            moved = max(abs(a[2] - run[0][2]) + abs(a[4] - run[0][4]) for a in run)
            if moved < 50.0:
                # sitting in a menu
                continue
            attempts += 1
            offsets, hint = [], None
            for _, _, x, y, z in run[::10]:
                position = track.locate(x, y, z, hint)
                offsets.append(999.0 if position is None else position.offset_m)
                hint = None if position is None else position.index
            assert sum(1 for o in offsets if o < 25.0) / len(offsets) > 0.95, meta["track"]
    # eleven retries, and for each layout taken from a session the tracker recorded, the road
    # driven just before the lap: the red bull ring, sugo and the ten of autumn ring
    assert attempts == 23


def test_the_track_is_named_from_five_seconds_of_driving(sector_map):
    right, unsure = 0, []
    for path in SESSIONS:
        meta, _, lap = session(path)
        match = sector_map.identify(middle_five_seconds(lap))
        assert match is not None, meta["track"]
        if match.track.name == meta["track"]:
            right += 1
        else:
            # layouts that share tarmac cannot be told apart from the shared part.
            # naming the wrong one is only a fault if it claimed to be sure
            assert not match.certain, (meta["track"], match.track.name)
            unsure.append(meta["track"])
    # the long layouts of autumn ring are made of its shorter ones
    assert right >= 41 and len([name for name in unsure if "Autumn Ring" not in name]) <= 1


def test_a_lap_driven_the_wrong_way_round_is_not_its_own_track(sector_map):
    for path in SESSIONS:
        meta, _, lap = session(path)
        match = sector_map.identify(list(reversed(middle_five_seconds(lap))))
        assert match is None or match.track.name != meta["track"]


def fixture_points(name):
    points = []
    for _, datagram in CaptureReader(FIXTURES / name):
        packet = decode(decrypt(datagram)[1])
        if packet.lap_count >= 1 and packet.speed_mps > 10:
            points.append(packet.position)
    return points


def test_a_layout_that_was_never_calibrated_is_refused(sector_map):
    """the le mans recording from the ps5: that layout is not in the map.

    coordinates are local to each track, so a lap runs close to the lines of
    several calibrated layouts. before the fit had to be close on average,
    30 of the 70 or so five-second stretches of a red bull ring lap, then not
    in the map either, were named as another track, most of them without doubt.
    """
    points = fixture_points("ps5-lemans-pitstop-20261127.gt7cap")
    assert sector_map.identify(points) is None
    windows = [points[start:start + 300] for start in range(0, len(points) - 300, 150)]
    assert len(windows) >= 6
    assert [w for w in windows if sector_map.identify(w) is not None] == []


def test_a_layout_calibrated_from_a_race_is_known_in_another_session(sector_map):
    """the red bull ring was mapped from a single-player race on 2026-12-04.

    this recording is an online lobby a week earlier, in another car. every
    five-second stretch of it that is named at all is named the red bull ring.
    """
    points = fixture_points("ps5-20261127-154926.gt7cap")
    assert sector_map.identify(points).track.slug == "red_bull_ring"
    windows = [points[start:start + 300] for start in range(0, len(points) - 300, 150)]
    named = [match.track.slug for match in map(sector_map.identify, windows) if match is not None]
    assert len(windows) >= 70 and len(named) > 0.9 * len(windows)
    assert set(named) == {"red_bull_ring"}


def test_the_map_is_exactly_what_the_build_tool_makes_from_the_recordings():
    built, skipped = build(CALIBRATION)
    assert skipped == []
    assert built == json.loads(MAP_FILE.read_text())


def test_a_track_is_found_by_its_name_however_it_is_written(sector_map):
    track = sector_map.get("Trial Mountain Circuit")
    assert track is sector_map.get("trial  mountain circuit") is sector_map.get("trial_mountain_circuit")
    assert (track.sectors, round(track.length_m)) == (3, 5338)
    assert sector_map.get("Suzuka Circuit") is None
    # the boundaries divide the lap in order, and the last sector ends at the line
    for track in sector_map:
        assert track.splits_m == sorted(track.splits_m) and track.splits_m[-1] == track.length_m
