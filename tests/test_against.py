"""one lap set against another by place, and what the two did side by side."""

import asyncio
import math

import pytest

from builders import FakeTime
from gt7endurance.tracking.against import Along, pieces, place, shared_road
from gt7endurance.tracking.corners import Corner, corners, distances
from gt7endurance.tracking.findings import compare
from gt7endurance.tracking.trace import LapTrace
from test_traces import circle_trace


def circle(packets=3000, radius=400.0, turn=0.0, first=0, last=None):
    """a lap of a round track at a steady speed; turn moves every packet that many packets on."""
    last = packets if last is None else last
    angles = [2 * math.pi * (n + turn) / packets for n in range(first, last)]
    count = len(angles)
    return LapTrace(tuple(range(count)), tuple(radius * math.cos(a) for a in angles), (0.0,) * count,
                    tuple(radius * math.sin(a) for a in angles), (50.0,) * count, (7000,) * count,
                    (255,) * count, (0,) * count, (4,) * count)


def drive(speeds, brake, throttle, gear=None, steering=None, z=0.0):
    """a lap along a straight road at these speeds in m/s, the car where its speed has taken it."""
    count, x = len(speeds), [0.0]
    for speed in speeds[:-1]:
        x.append(x[-1] + speed / 60)
    side = z if isinstance(z, list) else [z] * count
    return LapTrace(tuple(range(count)), tuple(x), (0.0,) * count, tuple(side), tuple(speeds),
                    (7000,) * count, tuple(throttle), tuple(brake), tuple(gear or [4] * count),
                    steering=None if steering is None else tuple(steering))


def ramp(start, end, packets):
    return [start + (end - start) * n / packets for n in range(packets)]


def one_corner(braking_from=300, slow_to=30.0, gear=2, full_from=440, turn_from=380, z=0.0):
    """a straight, one corner braked for, and a straight: 60 m/s down to slow_to and back."""
    speeds = [60.0] * braking_from + ramp(60, slow_to, 120) + ramp(slow_to, 60, 200) + [60.0] * 400
    count, low = len(speeds), braking_from + 120
    brake = [0] * braking_from + [200] * 110 + [0] * (count - braking_from - 110)
    throttle = [255] * braking_from + [0] * (full_from - braking_from) + [255] * (count - full_from)
    gears = [5] * braking_from + [gear] * 200 + [5] * (count - braking_from - 200)
    steering = [0.0] * turn_from + [0.5] * (low + 60 - turn_from) + [0.0] * (count - low - 60)
    return drive(speeds, brake, throttle, gears, steering, z)


def rows_of(found, number):
    (piece,) = [piece for piece in found["pieces"] if piece["number"] == number]
    return {row["what"]: row for row in piece["rows"]}


def test_a_lap_is_put_on_another_laps_road_where_the_car_was():
    a = circle()
    metres = distances(a)
    # the same lap is where its own packets are
    assert place(a, a) == pytest.approx(metres, abs=1e-6)
    # a lap driven half a packet on from that is half a packet further round
    on = place(a, circle(turn=0.5))
    step = metres[1]
    assert on[10] == pytest.approx(metres[10] + step / 2, rel=1e-3)
    # somewhere else altogether it is nowhere on it
    away = circle()
    away = LapTrace(away.ticks, tuple(x + 5000 for x in away.x), *[getattr(away, name) for name in
                    ("y", "z", "speed", "rpm", "throttle", "brake", "gear")])
    assert set(place(a, away)) == {None}


def test_laps_that_begin_and_end_either_side_of_the_line_are_placed_whole():
    a = circle()
    total = distances(a)[-1]
    # its first packet is nearest the end of the other's road: that packet is left out, no more
    early = place(a, circle(turn=-0.6))
    assert early[0] is None and None not in early[1:]
    assert early[1] == pytest.approx(0.4 * total / 2999, rel=0.01)
    # its last packet is past where the other lap ended: that packet is left out, no more
    late = place(a, circle(turn=0.6))
    assert late[-1] is None and None not in late[:-1]
    assert all(after > before for before, after in zip(late, late[1:-1]))
    assert late[-2] == pytest.approx(total - 0.4 * total / 2999, rel=0.01)


def test_a_lap_begun_part_way_round_is_compared_over_the_road_it_drove():
    a = circle()
    half = place(a, circle(first=1500))
    metres = distances(a)
    assert half[0] == pytest.approx(metres[1500], rel=1e-6) and None not in half
    one, two = Along.own(a), Along(circle(first=1500), half)
    assert shared_road(one, two) == (0.0, pytest.approx(metres[-1], abs=1.0))
    cut = [Corner(1, 300, 400, 450, 2000), Corner(2, 2000, 2100, 2150, 2999)]
    run_up, first, second = pieces(one, two, cut)
    # it was not on the road when the first corner began, so no time is counted there
    assert run_up["lost_s"] is None and first["lost_s"] is None
    assert second["lost_s"] == pytest.approx(0, abs=1e-6)


def test_time_is_lost_in_the_piece_it_was_lost_in_and_the_worst_are_ranked():
    a = circle_trace()
    slow = circle_trace(stretch=(1000, 1200, 3))
    one, two = Along.own(a), Along(slow, place(a, slow))
    cut = [Corner(1, 300, 400, 450, 900), Corner(2, 900, 1100, 1150, 2000), Corner(3, 2000, 2100, 2150, 2999)]
    found = pieces(one, two, cut)
    assert [piece["number"] for piece in found] == [0, 1, 2, 3]
    # four hundred packets more through corner 2, and nowhere else
    assert [piece["lost_s"] for piece in found] == pytest.approx([0, 0, 400 / 60, 0], abs=1e-6)
    assert [piece.get("rank") for piece in found] == [None, None, 1, None]
    assert found[2]["a_s"] == pytest.approx(1100 / 60, abs=0.02)
    # each lap on its own clock
    quick = Along(slow, place(a, slow), tick_s=1 / 120)
    assert pieces(one, quick, cut)[2]["lost_s"] == pytest.approx(1500 / 120 - 1100 / 60, abs=0.02)
    assert pieces(one, two, []) == []


def test_both_laps_figures_are_given_for_a_corner_and_the_difference_between_them():
    a = one_corner()
    # braked for twelve packets later, slowed to 33 and not 30, a gear higher, on full throttle
    # earlier, turned in later, and a metre and a half to one side
    b = one_corner(braking_from=312, slow_to=33.0, gear=3, full_from=432, turn_from=395, z=1.5)
    (corner,) = corners(a)
    one = Along.own(a)
    two = Along(b, place(a, b))
    found = compare(one, two, [corner], 15_000, 15_100)
    rows = rows_of(found, 1)
    at = lambda trace, packet: f"{round(trace.x[packet]):,} m"

    assert rows["Brakes on"] == {"what": "Brakes on", "a": at(a, 300), "b": at(b, 312), "against": "12 m later"}
    assert rows["Brakes off"]["a"] == at(a, 410) and rows["Brakes off"]["against"].endswith("m later")
    slowest = rows["Slowest"]
    assert slowest["a"].startswith("108 km/h at ") and slowest["b"].startswith("119 km/h at ")
    assert slowest["against"] == "11 km/h faster"
    assert rows["Gear at its slowest"] == {"what": "Gear at its slowest", "a": "2nd", "b": "3rd", "against": "higher"}
    assert rows["Full throttle from"]["a"] == at(a, 440) and rows["Full throttle from"]["b"] == at(b, 432)
    assert rows["Full throttle from"]["against"].endswith("m earlier") or rows["Full throttle from"]["against"].endswith("m later")
    # 140 packets on neither pedal against 120
    assert rows["On neither pedal"] == {"what": "On neither pedal", "a": "0.5 s", "b": "0.2 s", "against": "0.3 s shorter"}
    turned = rows["Wheel past 15° to the left"]
    assert (turned["a"], turned["b"]) == (at(a, 380), at(b, 395)) and turned["against"].endswith("m later")
    # z runs down the map, so a car further down it than one heading along x is to its right
    assert rows["Line where A is slowest"]["against"] == "1.5 m to the right of A"
    assert rows["Fastest before the next corner"]["against"] == "the same"
    took = rows["Time from here to the next corner"]
    assert float(took["b"][:-2]) - float(took["a"][:-2]) == pytest.approx(found["pieces"][-1]["lost_s"], abs=0.002)
    assert found["lap"][0] == {"what": "Lap time", "a": "0:15.000", "b": "0:15.100", "against": "0.100 s slower"}


def test_what_the_packets_cannot_tell_apart_is_the_same_and_nothing_is_advised():
    a = one_corner()
    # a packet later on the brakes is a metre at this speed: not told apart
    b = one_corner(braking_from=301)
    found = compare(Along.own(a), Along(b, place(a, b)), corners(a), 15_000, 15_000)
    rows = rows_of(found, 1)
    assert rows["Brakes on"]["against"] == "the same"
    assert rows["Line where A is slowest"]["against"] == "the same"
    assert found["lap"][0]["against"] == "the same"
    # a lap that does not brake where the other does is said to be just that
    coast = one_corner()
    coast = LapTrace(*[getattr(coast, name) for name in ("ticks", "x", "y", "z", "speed", "rpm", "throttle")],
                     (0,) * len(coast), coast.gear)
    rows = rows_of(compare(Along.own(a), Along(coast, place(a, coast)), corners(a)), 1)
    assert (rows["Brakes on"]["b"], rows["Brakes on"]["against"]) == ("does not brake", "only A")
    assert "Brakes off" not in rows and "Wheel past 15° to the left" not in rows
    # every word of it is a figure or a difference: none of it says what to do or how good it was
    said = " ".join(" ".join(row.values()) for piece in found["pieces"] for row in piece["rows"])
    said += " ".join(" ".join(row.values()) for row in found["lap"])
    for word in ("should", "try", "too ", "better", "worse", "good", "bad", "mistake", "fix", "because"):
        assert word not in said.lower()


def test_what_each_lap_was_driven_with_is_set_side_by_side():
    from gt7endurance.tracking.findings import like_for_like

    a, b = one_corner(), one_corner()
    fuel = lambda trace, litres: trace.with_later(fuel=tuple(litres - 0.001 * n for n in range(len(trace))))
    one, two = Along.own(fuel(a, 95.0)), Along.own(fuel(b, 71.4))
    rows = {row["what"]: row for row in like_for_like(one, two, (
        {"car": "Supra Racing Concept '18", "compound": "Racing Soft", "tyre_laps": 2},
        {"car": "AMG GT3 '20", "compound": "Racing Hard", "tyre_laps": 6}))}
    assert rows["Car"]["against"] == "another car"
    assert rows["Tyres"] == {"what": "Tyres", "a": "Racing Soft", "b": "Racing Hard", "against": "another compound"}
    assert rows["Laps on those tyres, this one counted"]["against"] == "4 more"
    assert rows["Fuel on board as the lap began"] == {
        "what": "Fuel on board as the lap began", "a": "95.0 l", "b": "71.4 l", "against": "23.6 l less"}

    # the same car on the same tyres with the same fuel is said to be the same
    same = {"car": "AMG GT3 '20", "compound": "Racing Hard", "tyre_laps": 3}
    rows = like_for_like(one, Along.own(fuel(b, 95.2)), (same, dict(same)))
    assert [row["against"] for row in rows] == ["the same"] * 4
    # what is not known is said to be not known, and nothing is made of it
    rows = {row["what"]: row for row in like_for_like(Along.own(a), Along.own(b), (
        {"car": "AMG GT3 '20", "compound": None, "tyre_laps": None},
        {"car": None, "compound": "Racing Hard", "tyre_laps": 4}))}
    assert rows["Car"] == {"what": "Car", "a": "AMG GT3 '20", "b": "not known", "against": ""}
    assert rows["Tyres"] == {"what": "Tyres", "a": "not entered", "b": "Racing Hard", "against": ""}
    assert set(rows) == {"Car", "Tyres"}
    assert like_for_like(Along.own(a), Along.own(b), ({}, {})) == []


def test_the_server_sets_one_stored_lap_against_another(tmp_path):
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
    laps = server.store.laps(session.session_id)
    # lap 3 crawled through three hundred packets of its first sector: five seconds
    asyncio.run(server.cmd_compare({"a": laps[1].id, "b": laps[2].id, "id": 9}))
    answer = said[-1]
    assert (answer["type"], answer["id"], answer["a"], answer["b"]) == ("comparison", 9, laps[1].id, laps[2].id)
    assert answer["lap"][0]["against"] == "5.000 s slower"
    # both laps of one session, on the fuel the recording gave them
    assert answer["lap"][1] == {"what": "Car", "a": "AMG GT3 '20", "b": "AMG GT3 '20", "against": "the same"}
    assert answer["lap"][2]["what"] == "Fuel on board as the lap began" and answer["lap"][2]["against"] == "the same"
    lost = [piece["lost_s"] for piece in answer["pieces"]]
    assert sum(lost) == pytest.approx(5.0, abs=0.05)
    worst = max(answer["pieces"], key=lambda piece: piece["lost_s"])
    assert worst["rank"] == 1 and worst["lost_s"] == pytest.approx(5.0, abs=0.05)
    assert [row["what"] for row in worst["rows"]][0] in ("Time from here to the next corner", "Time to the first corner")
    with pytest.raises(ValueError):
        asyncio.run(server.cmd_compare({"a": laps[1].id, "b": 9999}))
