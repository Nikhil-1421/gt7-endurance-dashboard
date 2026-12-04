import math

import pytest

from gt7endurance.tracking.line import STEP, TICK_S, RacingLine, SectorTimer

RADIUS = 500.0


def circle(seconds, start_angle=0.0, radius=RADIUS):
    """one lap of a round track at steady speed: (x, z, speed) per packet."""
    packets = round(seconds / TICK_S)
    speed = 2 * math.pi * radius / seconds
    return [(radius * math.cos(start_angle + 2 * math.pi * i / packets),
             radius * math.sin(start_angle + 2 * math.pi * i / packets), speed)
            for i in range(packets)]


def drive(timer, trace, start_id, flags_at=None):
    timer.lap_started(start_id)
    for offset, (x, z, _) in enumerate(trace):
        timer.feed(start_id + offset, x, z, (flags_at or {}).get(offset, ()))
    return timer.lap_completed(start_id + len(trace))


def test_a_lap_becomes_a_line_with_gates_a_sector_apart():
    line = RacingLine.build(circle(90))
    # 90 s at 30 s a sector
    assert line.sectors == 3 and len(line.gates) == 2
    assert len(line.points) == math.ceil(round(90 / TICK_S) / STEP)
    (x, z, dx, dz) = line.gates[0]
    assert math.hypot(x, z) == pytest.approx(RADIUS, abs=0.01)
    # a third of the way round, pointing along the track
    assert math.atan2(z, x) == pytest.approx(2 * math.pi / 3, abs=0.001)
    assert x * dx + z * dz == pytest.approx(0, abs=0.5)


def test_sector_count_follows_lap_length_within_limits():
    assert RacingLine.build(circle(40)).sectors == 3
    assert RacingLine.build(circle(251)).sectors == 8
    assert RacingLine.build(circle(600)).sectors == 12
    with pytest.raises(ValueError):
        RacingLine.build(circle(1.5))


def test_the_lines_own_lap_times_as_equal_sectors():
    trace = circle(90)
    lap = drive(SectorTimer(RacingLine.build(trace)), trace, 1000)
    assert sum(lap.ms) == round(len(trace) * 1001 / 60)
    assert max(lap.ms) - min(lap.ms) <= 20
    assert lap.flags == ((), (), ())


def test_a_slower_lap_on_a_different_line_is_timed_at_the_same_gates():
    line = RacingLine.build(circle(90))
    # 3 m wider and 6 s slower, evenly
    lap = drive(SectorTimer(line), circle(96, radius=RADIUS + 3), 5000)
    assert all(ms == pytest.approx(32_000, abs=20) for ms in lap.ms)


def test_time_lost_in_one_sector_shows_in_that_sector_only():
    line = RacingLine.build(circle(90))
    slow = circle(90)
    # stand still for 5 s halfway round the second sector
    halfway = len(slow) // 2
    slow = slow[:halfway] + [slow[halfway]] * round(5 / TICK_S) + slow[halfway:]
    lap = drive(SectorTimer(line), slow, 100)
    assert lap.ms[0] == pytest.approx(30_000, abs=20)
    assert lap.ms[1] == pytest.approx(35_000, abs=20)
    assert lap.ms[2] == pytest.approx(30_000, abs=20)


def test_flags_land_on_the_sector_they_happened_in():
    trace = circle(90)
    line = RacingLine.build(trace)
    third = len(trace) // 3
    lap = drive(SectorTimer(line), trace, 0, {10: ("pit",), third + 50: ("off",), third + 51: ("off",)})
    assert lap.flags == (("pit",), ("off",), ())


def test_a_lap_not_seen_from_its_start_has_flags_but_no_times():
    trace = circle(90)
    timer = SectorTimer(RacingLine.build(trace))
    timer.lap_started(None)
    for offset, (x, z, _) in enumerate(trace[2000:]):
        timer.feed(9000 + offset, x, z)
    lap = timer.lap_completed(9000 + len(trace) - 2000)
    assert lap.ms == (None, None, None)
    # the lap after it is timed
    assert drive(timer, trace, 20_000).ms[0] == pytest.approx(30_000, abs=20)


def test_a_gate_jumped_over_leaves_the_lap_untimed():
    trace = circle(90)
    timer = SectorTimer(RacingLine.build(trace))
    third = len(trace) // 3
    # the car is moved from before the first gate to after it, far off to one side
    jumped = trace[:third - 20] + [(x * 1.5, z * 1.5, v) for x, z, v in trace[third - 20:third + 20]] \
        + trace[third + 20:]
    assert drive(timer, jumped, 0).ms == (None, None, None)


def test_gates_are_only_crossed_forwards():
    trace = circle(90)
    timer = SectorTimer(RacingLine.build(trace))
    third = len(trace) // 3
    # roll back across the first gate and forwards again: crossed once, the second time not counted
    wobble = trace[:third + 30] + trace[third + 30:third - 30:-1] + trace[third - 30:]
    lap = drive(timer, wobble, 0)
    assert len(lap.ms) == 3 and sum(lap.ms) == round(len(wobble) * 1001 / 60)


def test_distance_from_the_line_and_where_along_it():
    line = RacingLine.build(circle(90))
    offset, index = line.locate(RADIUS + 12, 0.0, hint=0)
    assert offset == pytest.approx(12, abs=0.1) and index in (0, len(line.points) - 1)
    # with a stale hint the whole line is searched
    offset, index = line.locate(0.0, -(RADIUS - 4), hint=3)
    assert offset == pytest.approx(4, abs=0.1)
    assert index == pytest.approx(len(line.points) * 3 / 4, abs=2)
    assert line.speed_at(index) == pytest.approx(2 * math.pi * RADIUS / 90, abs=0.01)
    # a quarter of a lap on to the start, and five points past it
    assert line.packets_between(index, 5) == pytest.approx((len(line.points) / 4 + 5) * STEP, abs=3 * STEP)


def test_a_line_survives_being_stored():
    line = RacingLine.build(circle(90))
    assert RacingLine.from_dict(line.as_dict()) == line


def test_a_lap_that_began_partway_round_is_no_racing_line():
    whole = circle(90)
    with pytest.raises(ValueError, match="does not come back"):
        RacingLine.build(whole[len(whole) // 8:])
    # a lap begun a little before the line, as from a grid, overlaps itself and is fine
    from_the_grid = whole[-200:] + whole
    assert RacingLine.build(from_the_grid).sectors == 3


def test_the_games_boundaries_become_gates_with_equal_parts_inside_each():
    trace = circle(120)
    packets = len(trace)
    # the game splits this lap after 20 s and 95 s, the first between two packets
    splits = (20 / TICK_S + 0.4, 95 / TICK_S)
    line = RacingLine.build(trace, splits)

    # 20 s is one part, 75 s is two or three, 25 s is one
    assert line.groups == (1, 2, 1) and line.sectors == 4
    lap = drive(SectorTimer(line), trace, 1000)
    assert sum(lap.ms) == pytest.approx(packets * TICK_S * 1000, abs=1)
    part = 0.4 * TICK_S * 1000
    assert line.grouped(lap.ms) == pytest.approx((20_000 + part, 75_000 - part, 25_000), abs=4)
    # the two parts of the middle sector took the same time
    assert lap.ms[1] == pytest.approx(lap.ms[2], abs=2)


def test_a_part_that_could_not_be_timed_leaves_its_game_sector_untimed():
    line = RacingLine.build(circle(120), (20 / TICK_S, 95 / TICK_S))
    assert line.grouped((20_000, None, 37_000, 25_000)) == (20_000, None, 25_000)
    # times from before the line had the game's sectors, or from another line
    assert line.grouped((40_000, 40_000, 40_000)) is None
    assert RacingLine.build(circle(120)).grouped((30_000,) * 4) is None


def test_the_games_sectors_survive_being_stored():
    line = RacingLine.build(circle(120), (20 / TICK_S, 95 / TICK_S))
    assert RacingLine.from_dict(line.as_dict()) == line
    plain = RacingLine.build(circle(120))
    assert "groups" not in plain.as_dict() and RacingLine.from_dict(plain.as_dict()).groups == ()


def test_boundaries_out_of_order_or_at_the_very_ends_are_refused():
    trace = circle(120)
    for splits in ((95 / TICK_S, 20 / TICK_S), (1.0,), (len(trace) - 1.0,)):
        with pytest.raises(ValueError):
            RacingLine.build(trace, splits)
