"""calibrating a layout from a lap of a session the tracker recorded."""

import json
from types import SimpleNamespace

import pytest

from builders import build_datagram
from gt7endurance.sectors.map import MAP_FILE
from gt7endurance.telemetry.capture import CaptureWriter
from gt7endurance.tools import sector_from_recording as tool
from gt7endurance.tools.sector_build import build
from test_game_sectors import flying_lap, recording


def recorded_race(path, lap, lap_ms, skip=None, pause=None):
    """a recording of the calibration lap driven three times over, as a race would be saved."""
    script = [(row, 1, -1) for row in lap] + [(row, 2, lap_ms) for row in lap] \
        + [(row, 3, lap_ms) for row in lap[:200]]
    with CaptureWriter(path) as writer:
        for n, (row, count, last) in enumerate(script):
            if skip == n:
                continue
            writer.write(build_datagram(
                packet_id=7000 + n, lap_count=count, last_lap_raw=last,
                position=(float(row["x"]), float(row["y"]), float(row["z"])),
                speed_mps=float(row["speed_kmh"]) / 3.6, flags=1 | (2 if pause == n else 0)), n)
    return path


@pytest.fixture(scope="module")
def trial_mountain():
    rows, meta = recording("trial_mountain_circuit")
    return flying_lap(rows, meta)[1], meta


def test_a_lap_of_a_recorded_race_gives_the_same_map_as_the_capture_tool(tmp_path, trial_mountain):
    lap, meta = trial_mountain
    lap_ms = round(sum(meta["sector_times"]) * 1000)
    seen = tool.packets(recorded_race(tmp_path / "race.gt7cap", lap, lap_ms))
    rows, lap_s = tool.calibration(seen, 2, meta["sector_times"])
    assert lap_s == lap_ms / 1000
    # the lap, two seconds before it and one after, with a clock counted from the packets
    assert [r["lap"] for r in rows].count(2) == len(lap) and len(rows) == len(lap) + 180
    timed = [r for r in rows if r["lap"] == 2]
    assert (timed[0]["lap_time_s"], timed[-1]["lap_time_s"]) == (0.017, round(len(lap) / 60, 3))

    written = tool.write(tmp_path / "calibration", tool.track_named("Trial Mountain Circuit"), 2,
                         meta["sector_times"], rows, lap_s, "20261204-120000", "race.gt7cap")
    assert json.loads(written.read_text())["laps"] == {"2": lap_s}
    built, skipped = build(tmp_path / "calibration")
    assert skipped == []
    mine = built["tracks"]["trial_mountain_circuit"]
    theirs = json.loads(MAP_FILE.read_text())["tracks"]["trial_mountain_circuit"]
    # boundaries within a metre of where the capture tool's own lap clock put them
    assert [b["at_m"] for b in mine["boundaries"]] == pytest.approx(
        [b["at_m"] for b in theirs["boundaries"]], abs=1.0)
    assert mine["length_m"] == pytest.approx(theirs["length_m"], abs=1.5)
    assert mine["sectors"] == theirs["sectors"]


@pytest.mark.parametrize("change, said", [
    # the recording begins after lap 1 did and ends before lap 3 does
    ({"number": 1}, "not in the recording from its start to its end"),
    ({"number": 3}, "not in the recording from its start to its end"),
    ({"sectors": [50.0, 50.0, 50.033]}, None),
    ({"sectors": [50.0, 50.0, 51.0]}, "a wrong lap, or a mistyped time"),
    ({"skip": 12_000}, "packets are missing"),
    ({"pause": 12_000}, "paused partway round"),
])
def test_a_lap_that_will_not_do_is_refused_with_the_reason(tmp_path, trial_mountain, change, said):
    lap, meta = trial_mountain
    lap_ms = round(sum(meta["sector_times"]) * 1000)
    assert lap_ms == 150_033
    seen = tool.packets(recorded_race(tmp_path / "race.gt7cap", lap, lap_ms,
                                      change.get("skip"), change.get("pause")))
    arguments = (seen, change.get("number", 2), change.get("sectors", meta["sector_times"]))
    if said is None:
        tool.calibration(*arguments)
    else:
        with pytest.raises(ValueError, match=said):
            tool.calibration(*arguments)


def test_of_several_laps_with_one_number_the_one_timed_at_the_sector_times_is_taken():
    def lap(count, last_ms):
        return [SimpleNamespace(lap_count=count, last_lap_ms=last_ms)] * 3

    # three runs in one recording, a lap 1 in each
    seen = lap(0, None) + lap(1, None) + lap(2, 70_000) + lap(0, None) + lap(1, None) \
        + lap(2, 71_500) + lap(0, None) + lap(1, None) + lap(2, 69_000)
    assert tool.the_lap(seen, 1, 70.0) == (3, 6)
    assert tool.the_lap(seen, 1, 71.5) == (12, 15)
    # none was timed at that: the last is taken, and refused when its time is looked at
    assert tool.the_lap(seen, 1, 60.0) == (21, 24)


def test_the_track_has_to_be_one_layout_of_the_list():
    assert tool.track_named("red bull ring").name == "Red Bull Ring"
    assert tool.track_named("Trial Mountain Circuit").name == "Trial Mountain Circuit"
    with pytest.raises(ValueError, match="Red Bull Ring, Red Bull Ring Short Track"):
        tool.track_named("Red Bull")
    with pytest.raises(ValueError, match="matches: none"):
        tool.track_named("Brands Hatch Rallycross")
