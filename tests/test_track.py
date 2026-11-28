from pathlib import Path

import pytest

from builders import build_plain
from gt7endurance import catalog
from gt7endurance.catalog import TrackBounds
from gt7endurance.telemetry.capture import CaptureReader
from gt7endurance.telemetry.packet import decode
from gt7endurance.telemetry.pipeline import TelemetryPipeline, TelemetrySample
from gt7endurance.tracking.track import TrackDetector, crosses, direction, overlap

CAPTURE = Path(__file__).parent / "fixtures" / "captures" / "ps5-20261127-154926.gt7cap"

# a 1000 x 600 m rectangle driven clockwise, finish line on the bottom straight heading +x
OVAL = TrackBounds(1, ((500.0, -20.0), (500.0, 20.0)), "PX", (0.0, 0.0, 1000.0, 600.0))
CORNERS = [(0.0, 0.0), (1000.0, 0.0), (1000.0, 600.0), (0.0, 600.0)]


def drive(detector, laps, corners=CORNERS, start_lap=0, step=10.0, reverse=False):
    """drive the rectangle; the lap counter increases on crossing x = 500 on the z = 0 side."""
    path = []
    points = corners[::-1] if reverse else corners
    for a, b in zip(points, points[1:] + points[:1]):
        n = int(max(abs(b[0] - a[0]), abs(b[1] - a[1])) / step)
        path += [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n)]
    lap, packet_id, matches, previous = start_lap, 1, [], None
    for _ in range(laps + 1):
        for point in path:
            crossed_line = previous is not None and point[1] == previous[1] == 0.0 and (
                min(previous[0], point[0]) < 500.0 <= max(previous[0], point[0]))
            if crossed_line:
                lap += 1
            packet = decode(build_plain(packet_id=packet_id, lap_count=lap,
                                        position=(point[0], 0.0, point[1])))
            match = detector.process(TelemetrySample(packet, packet_id, 0, False))
            if match:
                matches.append((match, lap))
            packet_id += 1
            previous = point
    return matches


def test_geometry_helpers():
    assert overlap((0, 0, 10, 10), (0, 0, 10, 10)) == 1.0
    assert overlap((0, 0, 10, 10), (5, 0, 15, 10)) == pytest.approx(1 / 3)
    assert overlap((0, 0, 10, 10), (20, 20, 30, 30)) == 0.0
    assert crosses((0, 0), (10, 0), (5, -1), (5, 1)) is True
    assert crosses((0, 0), (4, 0), (5, -1), (5, 1)) is False
    assert crosses((0, 5), (10, 5), (5, -1), (5, 1)) is False
    assert (direction((0, 0), (1, 5)), direction((3, 0), (1, 5))) == ("PX", "NX")


def test_recognises_the_track_in_the_ps5_capture():
    detector = TrackDetector()
    found = []

    def on_sample(sample):
        match = detector.process(sample)
        if match:
            found.append((sample.packet.packet_id, match))

    pipeline = TelemetryPipeline(on_sample=on_sample)
    for received_ns, datagram in CaptureReader(CAPTURE):
        pipeline.feed(datagram, received_ns)

    assert len(found) == 1
    packet_id, match = found[0]
    assert packet_id == 806_835                       # the first finish-line crossing
    assert catalog.tracks()[match.track_id].name == "Red Bull Ring"
    assert match.overlap > 0.94
    assert match.runner_up_overlap < 0.5              # the short layout shares the line


def test_match_is_made_at_the_first_finish_line_crossing_and_reported_once():
    detector = TrackDetector([OVAL])
    matches = drive(detector, laps=3)
    assert [(m.track_id, lap) for m, lap in matches] == [(1, 2)]
    assert matches[0][0].overlap > 0.97
    assert matches[0][0].runner_up_overlap is None
    assert detector.match == matches[0][0]


def test_the_start_of_lap_one_is_not_treated_as_a_line_crossing():
    detector = TrackDetector([OVAL])
    packet = decode(build_plain(packet_id=1, lap_count=0, position=(495.0, 0.0, 0.0)))
    detector.process(TelemetrySample(packet, 1, 0, False))
    packet = decode(build_plain(packet_id=2, lap_count=1, position=(505.0, 0.0, 0.0)))
    assert detector.process(TelemetrySample(packet, 2, 0, False)) is None


def test_no_match_when_the_car_has_covered_too_little_of_the_layout():
    big = TrackBounds(1, OVAL.line, "PX", (0.0, 0.0, 3000.0, 2500.0))
    assert drive(TrackDetector([big]), laps=3) == []


def test_no_match_when_the_crossing_direction_is_wrong():
    assert drive(TrackDetector([OVAL]), laps=3, reverse=True) == []
    reverse_layout = TrackBounds(2, OVAL.line, "NX", OVAL.box)
    matches = drive(TrackDetector([OVAL, reverse_layout]), laps=3, reverse=True)
    assert [m.track_id for m, _ in matches] == [2]


def test_no_match_when_no_known_finish_line_was_crossed():
    elsewhere = TrackBounds(1, ((500.0, 300.0), (500.0, 340.0)), "PX", OVAL.box)
    assert drive(TrackDetector([elsewhere]), laps=3) == []


def test_layouts_sharing_a_line_are_told_apart_by_the_area_covered():
    short = TrackBounds(2, OVAL.line, "PX", (300.0, 0.0, 1000.0, 300.0))
    matches = drive(TrackDetector([short, OVAL]), laps=2)
    assert [m.track_id for m, _ in matches] == [1]
    assert matches[0][0].runner_up_overlap == pytest.approx(0.35, abs=0.02)


def test_no_match_when_two_layouts_fit_about_equally():
    twin = TrackBounds(2, OVAL.line, "PX", (0.0, 0.0, 1000.0, 640.0))
    assert drive(TrackDetector([OVAL, twin]), laps=3) == []


def test_layouts_a_few_metres_apart_are_told_apart_by_which_the_car_stayed_inside():
    # two layouts of one circuit: the second bulges 4 m further out along one side, as a
    # chicane does. their outlines overlap almost completely
    plain = TrackBounds(8, OVAL.line, "PX", (0.0, 0.0, 1000.0, 600.0))
    bulged = TrackBounds(9, OVAL.line, "PX", (0.0, 0.0, 1004.0, 600.0))

    # driven out to x = 1003.5: outside the plain layout by more than the allowance
    wide = [(0.0, 0.0), (1003.5, 0.0), (1003.5, 600.0), (0.0, 600.0)]
    detector = TrackDetector([plain, bulged])
    matches = drive(detector, 1, corners=wide)
    assert [m.track_id for m, _ in matches] == [9]
    assert detector.candidates == ()

    # driven on the plain layout the car is inside both, so neither is picked: both are offered
    detector = TrackDetector([plain, bulged])
    assert drive(detector, 1) == []
    assert set(detector.candidates) == {8, 9}

    # outside both by more than the allowance: neither
    detector = TrackDetector([plain, bulged])
    too_wide = [(0.0, 0.0), (1007.0, 0.0), (1007.0, 600.0), (0.0, 600.0)]
    assert drive(detector, 1, corners=too_wide) == []


def test_le_mans_with_chicanes_is_told_from_the_layout_without():
    bounds = {b.track_id: b for b in catalog.track_bounds()}
    with_chicanes, without = bounds[454], bounds[854]
    assert catalog.tracks()[454].name == "24 Heures du Mans Racing Circuit"
    assert overlap(with_chicanes.box, without.box) > 0.99
    # the extent of a lap driven on the chicane layout in the recorded race
    driven = (-1350.7, -2573.0, 1374.1, 2808.7)
    from gt7endurance.tracking.track import inside
    assert inside(driven, with_chicanes.box) and not inside(driven, without.box)


def test_every_bundled_layout_with_bounds_has_a_name_and_sane_geometry():
    tracks = catalog.tracks()
    bounds = catalog.track_bounds()
    assert len(bounds) == 102 and len(tracks) == 122
    assert len({b.track_id for b in bounds}) == len(bounds)
    for b in bounds:
        assert b.track_id in tracks
        assert b.direction in ("PX", "NX")
        assert b.box[0] < b.box[2] and b.box[1] < b.box[3]
        for x, z in b.line:
            assert b.box[0] - 60 <= x <= b.box[2] + 60 and b.box[1] - 60 <= z <= b.box[3] + 60


def test_bundled_car_and_track_tables():
    assert catalog.car_name(3531) == "AMG GT3 '20"
    assert catalog.car_name(999_999_999) is None
    assert len(catalog.cars()) == 590
    red_bull_ring = catalog.tracks()[470]
    assert (red_bull_ring.name, red_bull_ring.length_m, red_bull_ring.pit_lane_delta_ms) == (
        "Red Bull Ring", 4318, 25_000)
    assert all(t.length_m > 0 and t.name for t in catalog.tracks().values())
