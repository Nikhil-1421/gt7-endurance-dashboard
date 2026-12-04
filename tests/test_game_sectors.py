"""the game's own sectors in the live tracker, checked against what the game showed.

each recording in calibration/ is one lap with the sector times the game put
on screen for it. the lap is sent through the tracker as telemetry, with
nothing told to it, and has to come out named and timed the same.
"""

import csv
import json
import math
from pathlib import Path

import pytest

from builders import TICK_NS, FakeTime, build_datagram
from gt7endurance import catalog
from gt7endurance.sectors.map import SectorMap, slugify
from gt7endurance.storage.store import SessionConfig, Store
from gt7endurance.telemetry.pipeline import TelemetryPipeline
from gt7endurance.telemetry.protocol import KIND_C
from gt7endurance.tracking import layout
from gt7endurance.tracking.line import TICK_S
from gt7endurance.tracking.session import SessionTracker

CALIBRATION = Path(__file__).parent.parent / "calibration"
FOLDERS = sorted(p.name for p in CALIBRATION.iterdir() if p.is_dir())
# the same allowance the sector map itself is held to against these recordings
TOLERANCE_MS = 6
# northern isle is lapped in fifteen seconds: too short for two laps to show which clock the
# game's lap times are on, and the two clocks are 15 ms apart over a lap of it
UNSETTLED_MS = 16


def recording(folder):
    (path,) = (CALIBRATION / folder).glob("*.csv")
    (meta,) = (CALIBRATION / folder).glob("*.json")
    with open(path) as f:
        rows = sorted((r for r in csv.DictReader(f) if r.get("x")),
                      key=lambda r: int(r["packet_id"]))
    return rows, json.loads(meta.read_text())


def flying_lap(rows, meta):
    """the rows of the timed lap, and the two seconds before it."""
    number = int(min(meta["laps"], key=meta["laps"].get))
    laps = [int(r["lap"]) for r in rows]
    end = max(i for i in range(1, len(laps)) if laps[i] == number + 1 and laps[i - 1] == number)
    start = max(i for i in range(1, end) if laps[i] == number and laps[i - 1] != number)
    return rows[max(start - 120, 0):start], rows[start:end]


def datagram(row, packet_id, lap, last_lap_ms=-1):
    return build_datagram(
        packet_id=packet_id, lap_count=lap, last_lap_raw=last_lap_ms, car_code=3531,
        position=(float(row["x"]), float(row["y"]), float(row["z"])),
        speed_mps=float(row["speed_kmh"]) / 3.6, fuel_level=float(row["fuel"] or 50))


def two_laps(rows, meta):
    """the recorded lap driven twice over, as the game would send it."""
    before, lap = flying_lap(rows, meta)
    lap_ms = round(sum(meta["sector_times"]) * 1000)
    script = [(row, 0, -1) for row in before] + [(row, 1, -1) for row in lap] \
        + [(row, 2, lap_ms) for row in lap] + [(row, 3, lap_ms) for row in lap[:30]]
    return [datagram(row, 5000 + n, count, last) for n, (row, count, last) in enumerate(script)]


def tracker(tmp_path, time, track=None):
    store = Store(tmp_path / "sessions.db", wall_ms=time.wall_ms)
    config = SessionConfig(duration_ms=3_600_000)
    session = SessionTracker.create(store, config, time.mono_ns, time.wall_ms)
    if track is not None:
        session.choose_track(track)
    return store, session


def send(session, time, datagrams):
    pipeline = TelemetryPipeline(on_sample=session.on_sample)
    for sent in datagrams:
        time.follow(time.mono + TICK_NS)
        pipeline.feed(sent, time.mono)


@pytest.mark.parametrize("folder", FOLDERS)
def test_a_lap_is_named_and_timed_as_the_game_timed_it(tmp_path, folder):
    rows, meta = recording(folder)
    time = FakeTime()
    store, session = tracker(tmp_path, time)
    said = []
    session.on_change = said.append

    send(session, time, two_laps(rows, meta))

    expected = SectorMap.load().get(meta["track"])
    assert slugify(session.track) == expected.slug
    assert catalog.tracks()[session.track_id].sectors == expected.sectors
    line = session.racing_line
    assert len(line.groups) == expected.sectors == len(meta["sector_times"])
    assert sum(line.groups) == line.sectors
    assert (f"sectors: lap 1 is the racing line, the game's {expected.sectors} sectors "
            f"in {line.sectors} parts") in said

    first, second = store.laps(session.session_id)
    # the parts add up to the lap, to the packet
    assert sum(first.sectors["ms"]) == pytest.approx(first.ticks * TICK_S * 1000, abs=2)

    # the line was set from the first lap; the second is timed against its gates like any other
    shown = session.sector_times()
    assert shown["groups"] == list(line.groups)
    assert [row["number"] for row in shown["laps"]] == [1, 2]
    allowed = TOLERANCE_MS if session.clock_mode else UNSETTLED_MS
    assert session.clock_mode or folder == "northern_isle_speedway"
    for row in shown["laps"]:
        for mine, games in zip(row["ms"], meta["sector_times"], strict=True):
            assert mine == pytest.approx(games * 1000, abs=allowed)
        if session.clock_mode:
            assert sum(row["ms"]) == round(sum(meta["sector_times"]) * 1000)
    # lap 1 began at the start, so only lap 2 can be a best
    assert shown["laps"][0]["clean"][0] is False and all(shown["laps"][1]["clean"])
    assert shown["best_ms"] == shown["laps"][1]["ms"]
    assert shown["theoretical_best_ms"] == sum(shown["laps"][1]["ms"])


def lap_points(folder):
    rows, meta = recording(folder)
    return [(float(r["x"]), float(r["y"]), float(r["z"])) for r in flying_lap(rows, meta)[1]], meta


def test_every_calibrated_layout_fits_only_itself():
    """no lap of one calibrated layout passes for a lap of another, even driven well off its line."""
    sector_map = SectorMap.load()
    for folder in FOLDERS:
        points, meta = lap_points(folder)
        for wander in (0.0, 6.0):
            moved = [(x + wander * math.sin(i / 400), y, z + wander * math.cos(i / 400))
                     for i, (x, y, z) in enumerate(points)]
            found = layout.fits(sector_map, moved)
            assert [fit.layout.slug for fit in found] == [sector_map.get(meta["track"]).slug], \
                (folder, wander)


def test_a_lap_of_no_calibrated_layout_fits_none():
    sector_map = SectorMap.load()
    points, _ = lap_points("trial_mountain_circuit")
    # the same lap somewhere else in the world, and half a lap, and nothing at all
    assert layout.fits(sector_map, [(x + 5000, y, z) for x, y, z in points]) == []
    assert layout.fits(sector_map, points[:len(points) // 2]) == []
    assert layout.fits(sector_map, []) == []
    assert layout.crossings(sector_map.get("trial_mountain_circuit"), points[len(points) // 2:]) == ()


def test_the_first_lap_of_a_race_begins_behind_the_line_and_is_still_placed(tmp_path):
    """a race starts on the grid: lap 1 is longer than a lap by the run to the line."""
    rows, meta = recording("grand_valley_south")
    before, lap = flying_lap(rows, meta)
    grid = lap[-240:]
    lap_ms = round(sum(meta["sector_times"]) * 1000)
    script = [(row, 0, -1) for row in grid[:60]] + [(row, 1, -1) for row in grid[60:] + lap] \
        + [(row, 2, lap_ms + 3000) for row in lap] + [(row, 3, lap_ms) for row in lap] \
        + [(row, 4, lap_ms) for row in lap[:30]]
    time = FakeTime()
    store, session = tracker(tmp_path, time)
    send(session, time, [datagram(row, 5000 + n, count, last)
                         for n, (row, count, last) in enumerate(script)])

    assert session.track == "Grand Valley - South"
    shown = session.sector_times()
    assert len(shown["groups"]) == len(meta["sector_times"]) == 3
    first, second, third = (row["ms"] for row in shown["laps"])
    # the run from the grid is in the first sector of lap 1 and nowhere else
    assert first[0] == pytest.approx(meta["sector_times"][0] * 1000 + 3000, abs=40)
    assert first[1:] == pytest.approx([t * 1000 for t in meta["sector_times"][1:]],
                                      abs=TOLERANCE_MS)
    for row in (second, third):
        assert row == pytest.approx([t * 1000 for t in meta["sector_times"]], abs=TOLERANCE_MS)
    assert shown["laps"][0]["clean"] == [False, True, True]


def test_a_layout_picked_wrongly_by_hand_is_put_right_by_the_lap(tmp_path):
    rows, meta = recording("watkins_glen_short_course")
    names = {track.name: track.id for track in catalog.tracks().values()}
    time = FakeTime()
    store, session = tracker(tmp_path, time, track=names["Watkins Glen Long Course"])
    send(session, time, two_laps(rows, meta))

    assert session.track == "Watkins Glen Short Course"
    event = [e for e in store.events(session.session_id) if e.type == "track_identified"][-1]
    assert (event.payload["by"], event.payload["was"]) == ("path", names["Watkins Glen Long Course"])
    assert len(session.racing_line.groups) == len(meta["sector_times"])


def test_game_sectors_are_still_there_after_a_restart(tmp_path):
    rows, meta = recording("northern_isle_speedway")
    time = FakeTime()
    store, session = tracker(tmp_path, time)
    send(session, time, two_laps(rows, meta))
    before = session.sector_times()

    again = SessionTracker.resume(store, session.session_id, time.mono_ns, time.wall_ms)
    assert again.racing_line.groups == session.racing_line.groups == (1, 1)
    assert again.sector_times() == before


def test_without_the_sector_map_the_tracker_sets_its_own_gates(tmp_path):
    rows, meta = recording("trial_mountain_circuit")
    time = FakeTime()
    store, session = tracker(tmp_path, time)
    session.sector_map = None
    said = []
    session.on_change = said.append
    send(session, time, two_laps(rows, meta))

    assert "sectors: lap 1 is the racing line, 5 sectors" in said
    assert session.racing_line.groups == () and session.sector_times() is None
    assert "groups" not in store.session(session.session_id).racing_line


@pytest.mark.parametrize("folder", ["trial_mountain_circuit", "northern_isle_speedway",
                                    "special_stage_route_x"])
def test_the_lap_clock_in_the_recordings_counts_packets_and_ends_on_the_lap_time(folder):
    """what the tracker takes the longest packet's lap clock to be, held against the recordings."""
    rows, meta = recording(folder)
    _, lap = flying_lap(rows, meta)
    clock = [float(row["lap_time_s"]) for row in lap]
    # one packet on the first packet of the lap, and one more each packet after
    assert clock[0] == pytest.approx(1 / 60, abs=0.0011)
    assert all(b - a == pytest.approx(1 / 60, abs=0.0011) for a, b in zip(clock, clock[1:]))
    # the lap time the game then reported is within a packet of where the clock stopped
    assert 0 <= sum(meta["sector_times"]) - clock[-1] <= 1 / 60 + 0.001


def test_the_lap_clock_times_a_lap_whose_start_was_not_seen(tmp_path):
    rows, meta = recording("northern_isle_speedway")
    _, lap = flying_lap(rows, meta)
    time = FakeTime()
    store, session = tracker(tmp_path, time)
    send(session, time, two_laps(rows, meta))

    # the app is closed and opened again partway round a lap
    again = SessionTracker.resume(store, session.session_id, time.mono_ns, time.wall_ms)
    short = datagram(lap[300], 9000, 3, 15_475)
    send(again, time, [short])
    assert again.outlook(9000).current_lap_elapsed_ms is None

    row = lap[301]
    long = build_datagram(
        KIND_C, packet_id=9001, lap_count=3, last_lap_raw=15_475, car_code=3531,
        position=(float(row["x"]), float(row["y"]), float(row["z"])),
        speed_mps=float(row["speed_kmh"]) / 3.6, lap_clock_raw=5_033)
    send(again, time, [long])
    assert again.outlook(9001).current_lap_elapsed_ms == 5_033
    # only for the packet it came with
    assert again.outlook(9002).current_lap_elapsed_ms is None
