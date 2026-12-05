"""a lap cut into corners from its own trace."""

import asyncio

import pytest

from builders import FakeTime
from gt7endurance.tracking.corners import SWING, corners, distances, turns
from gt7endurance.tracking.trace import LapTrace
from test_game_sectors import flying_lap, recording


def lap(speeds, throttle=None):
    """a lap along a straight line, a metre and a bit a packet, at these speeds in m/s."""
    count = len(speeds)
    throttle = throttle or [255 if after >= now else 0 for now, after in zip(speeds, speeds[1:] + speeds[-1:])]
    return LapTrace(tuple(range(count)), tuple(1.25 * n for n in range(count)), (0.0,) * count,
                    (0.0,) * count, tuple(speeds), (7000,) * count, tuple(throttle), (0,) * count,
                    (4,) * count)


def ramp(start, end, packets):
    return [start + (end - start) * n / packets for n in range(packets)]


def real(folder):
    rows, meta = recording(folder)
    _, driven = flying_lap(rows, meta)
    count = len(driven)
    column = lambda name, scale=1.0: tuple(float(row[name]) * scale for row in driven)
    return meta, LapTrace(
        tuple(range(count)), column("x"), column("y"), column("z"), column("speed_kmh", 1 / 3.6),
        tuple(round(v) for v in column("rpm")), tuple(round(v) for v in column("throttle", 255)),
        tuple(round(v) for v in column("brake", 255)), tuple(int(v) for v in column("gear")))


def test_a_corner_is_where_the_car_slows_and_runs_to_where_it_next_slows():
    speeds = [60.0] * 300 + ramp(60, 30, 120) + ramp(30, 60, 200) + [60.0] * 300 \
        + ramp(60, 45, 60) + ramp(45, 60, 100) + [60.0] * 200
    found = corners(lap(speeds))
    assert [c.number for c in found] == [1, 2]
    one, two = found
    # it begins on the last packet within 1 km/h of full speed, not where the straight began
    assert (one.begins, one.slowest) == (301, 420)
    # full throttle from the slowest point on, so that is where the exit is
    assert one.exit == 420
    # the straight after it is its own, up to where the car slows for the next
    assert one.ends == two.begins == 921
    assert (two.slowest, two.ends) == (980, len(speeds) - 1)


def test_a_dip_too_small_is_no_corner_and_a_chicane_is_one():
    small = [60.0] * 200 + ramp(60, 58, 40) + ramp(58, 60, 40) + [60.0] * 200
    assert corners(lap(small)) == []
    # two lows with little speed regained between them
    chicane = [60.0] * 200 + ramp(60, 30, 100) + ramp(30, 32, 20) + ramp(32, 28, 20) \
        + ramp(28, 60, 200) + [60.0] * 100
    (only,) = corners(lap(chicane))
    assert only.slowest == 340 and chicane[only.slowest] == pytest.approx(28, abs=0.3)
    # regain ten km/h between them and they are two
    two = [60.0] * 200 + ramp(60, 30, 100) + ramp(30, 30 + SWING + 1, 40) \
        + ramp(30 + SWING + 1, 28, 40) + ramp(28, 60, 200)
    assert len(corners(lap(two))) == 2


def test_the_exit_is_where_the_throttle_is_held_full():
    speeds = [60.0] * 100 + ramp(60, 30, 100) + ramp(30, 60, 300) + [60.0] * 100
    throttle = [255] * 100 + [0] * 100 + [120] * 40 + [255] * 10 + [200] * 20 + [255] * 330
    (only,) = corners(lap(speeds, throttle))
    # ten packets at full and off again is not the exit; the next time it stays there is
    assert (only.slowest, only.exit) == (200, 270)
    # never held full: the corner runs to its end without an exit of its own
    (never,) = corners(lap(speeds, [255] * 100 + [180] * 500))
    assert never.exit == never.ends == 599


def test_a_lap_that_begins_or_ends_part_way_through_a_corner():
    # slowing from the first packet: the corner begins there
    (first,) = corners(lap(ramp(60, 30, 100) + ramp(30, 60, 200) + [60.0] * 100))
    assert (first.begins, first.slowest) == (0, 100)
    # still slowing as the lap ends: that low is not this lap's to name
    assert corners(lap([60.0] * 200 + ramp(60, 30, 100))) == []
    assert turns([1, 1, 1], 0.5) == []


def test_a_real_lap_of_laguna_seca_has_its_corners():
    meta, trace = real("weathertech_raceway_laguna_seca")
    found, metres = corners(trace), distances(trace)
    # eleven numbered turns, the first of them a kink taken without slowing
    assert len(found) == 9
    for before, corner in zip([None] + found, found):
        assert corner.begins < corner.slowest <= corner.exit <= corner.ends
        assert before is None or before.ends == corner.begins
        assert trace.speed[corner.begins] - trace.speed[corner.slowest] >= SWING
        assert trace.speed[corner.slowest] == min(trace.speed[corner.begins:corner.ends + 1])
    assert found[-1].ends == len(trace) - 1
    # the corkscrew is the slowest place on the lap, about two thirds of the way round
    slowest = min(found, key=lambda corner: trace.speed[corner.slowest])
    assert slowest.number == 6 and 0.6 < metres[slowest.slowest] / metres[-1] < 0.75
    assert metres[-1] == pytest.approx(meta["length_m"] if "length_m" in meta else 3546, rel=0.02)


def test_an_oval_lapped_without_slowing_has_no_corners():
    _, trace = real("daytona_tri_oval")
    assert corners(trace) == []
    # and the line the lap crosses gathering speed is not a low
    assert turns([50.0, 55.0, 60.0, 65.0, 60.0, 50.0], 3.0) == [(3, True)]


def test_the_server_answers_with_a_laps_corners_in_metres(tmp_path):
    from gt7endurance.storage.store import SessionConfig
    from gt7endurance.tools import serve
    from gt7endurance.tracking.session import SessionTracker
    from test_game_sectors import send
    from test_traces import race

    sent, lead, lap_packets, meta, lap_ms = race("lake_louise_short_track", 1500, 1800)
    time, said = FakeTime(), []
    server = serve.Server(tmp_path, send=said.append, mono_ns=time.mono_ns, wall_ms=time.wall_ms)
    session = SessionTracker.create(server.store, SessionConfig(duration_ms=3_600_000),
                                    time.mono_ns, time.wall_ms)
    send(session, time, sent)
    stored = server.store.laps(session.session_id)[1]
    trace = server.store.lap_trace(stored.id)
    asyncio.run(server.cmd_corners({"lap_id": stored.id, "id": 5}))
    answer = said[-1]
    assert (answer["type"], answer["id"], answer["lap_id"]) == ("corners", 5, stored.id)
    found, metres = corners(trace), distances(trace)
    assert len(answer["corners"]) == len(found) == 7
    assert answer["length_m"] == metres[-1]
    first = answer["corners"][0]
    assert first == {"number": 1, "begins_m": metres[found[0].begins], "slowest_m": metres[found[0].slowest],
                     "exit_m": metres[found[0].exit], "ends_m": metres[found[0].ends],
                     "begins_kmh": trace.speed[found[0].begins] * 3.6,
                     "slowest_kmh": trace.speed[found[0].slowest] * 3.6}
    with pytest.raises(ValueError):
        asyncio.run(server.cmd_corners({"lap_id": 9999}))
