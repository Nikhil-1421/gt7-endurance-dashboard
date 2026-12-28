"""looking back: the list of sessions, one session's laps, and any lap's trace."""

import asyncio

import pytest

from test_game_modes import MOVING, circuit, packets, remade, rig


def said_of(said, kind):
    return [m for m in said if isinstance(m, dict) and m.get("type") == kind]


async def a_night(tmp_path):
    """a race of three laps round a circle, laps in another car with no race on, and a
    session set up and never driven."""
    server, said, send, time = rig(tmp_path)
    await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
    await send(packets([(0, None, 5)], total_laps=3, car_code=3221, pre_race_position=4,
                       pre_race_car_count=8))
    await send(circuit(1, None, 600, 1005, laps=3, part=1.01, total_laps=3,
                       pre_race_position=2, pre_race_car_count=8))
    await send(packets([(0, None, 30), (1, None, 300), (2, 95_000, 60)], first_id=9000,
                       car_code=954, **MOVING))
    await server.cmd_end({"cmd": "end"})
    await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "mode": "practice"})
    return server, said


def test_the_sessions_with_laps_are_listed_newest_first(tmp_path):
    async def scenario():
        server, said = await a_night(tmp_path)
        await server.cmd_history({"cmd": "history", "id": 7})
        return said_of(said, "history")[-1]

    answer = asyncio.run(scenario())
    assert answer["id"] == 7
    warm_up, race = answer["sessions"]
    # the practice session nothing was driven in is not there to look back at
    assert (race["id"], race["mode"], race["warm_up"], race["laps"]) == (1, "race", False, 3)
    assert (race["race_laps"], race["place"], race["cars"], race["ended"]) == (3, 2, 8, True)
    # lap 1 is the start and no measure of a lap: the best is of the laps after it
    assert race["best_ms"] == 10_010
    assert (warm_up["id"], warm_up["warm_up"], warm_up["laps"], warm_up["car_code"]) == (
        2, True, 1, 954)
    assert warm_up["best_ms"] is None and warm_up["place"] is None


def test_a_session_is_looked_back_at_lap_by_lap(tmp_path):
    async def scenario():
        server, said = await a_night(tmp_path)
        await server.cmd_review({"cmd": "review", "session_id": 1})
        review = said_of(said, "review")[-1]
        best = review["session"]["best_lap_id"]
        await server.cmd_trace({"cmd": "trace", "lap_id": best,
                                "columns": ["ticks", "x", "z", "speed"]})
        with pytest.raises(ValueError, match="no lap 999"):
            await server.cmd_trace({"cmd": "trace", "lap_id": 999})
        return review, said_of(said, "trace")[-1]

    review, trace = asyncio.run(scenario())
    assert review["session"]["id"] == 1 and review["session"]["laps"] == 3
    laps = review["laps"]
    assert [(l["number"], l["kind"], l["counts"], l["traced"]) for l in laps] == [
        (1, "start", False, True), (2, "normal", True, True), (3, "normal", True, True)]
    assert [(l["position"], l["cars"]) for l in laps] == [(2, 8)] * 3
    # the tracker's own sectors, there being no map of a circle: every lap after the one
    # that set the line has them, and the best of each add up
    assert review["sectors"]["game"] is False and review["sectors"]["count"] >= 2
    timed = [l for l in laps if l["sectors_ms"]]
    assert timed and all(len(l["sectors_ms"]) == review["sectors"]["count"] for l in timed)
    assert sum(timed[-1]["sectors_ms"]) == pytest.approx(10_010, abs=20)
    assert review["others"] == []
    # a lap's trace is there for a session that is not being followed
    assert (trace["session"], trace["lap"]) == (1, laps[1]["number"])
    assert sorted(trace["columns"]) == ["speed", "ticks", "x", "z"]
    assert len(trace["columns"]["x"]) == 600


def test_the_best_laps_in_the_same_car_at_the_same_track_are_offered_from_other_sessions(tmp_path):
    from gt7endurance import catalog
    track = next(iter(catalog.tracks()))

    async def scenario():
        server, said, send, time = rig(tmp_path)
        for first_id, per_lap in ((1000, 600), (20_000, 660)):
            await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "minutes": 10})
            await send(packets([(0, None, 5)], first_id=first_id, car_code=3221))
            await server.cmd_track({"cmd": "track", "track_id": track})
            await send(circuit(1, None, per_lap, first_id + 1000, laps=3, part=1.01))
            await server.cmd_end({"cmd": "end"})
        await server.cmd_review({"cmd": "review", "session_id": 2})
        return said_of(said, "review")[-1]

    review = asyncio.run(scenario())
    assert [(o["session"], o["duration_ms"]) for o in review["others"]] == [(1, 10_010)] * 2
    assert all(o["same_car"] and o["car"] == review["session"]["car"] for o in review["others"])
    assert review["session"]["best_ms"] == 11_011


def test_laps_in_other_cars_at_the_track_are_offered_after_this_cars(tmp_path):
    from gt7endurance import catalog
    track = next(iter(catalog.tracks()))

    async def scenario():
        server, said, send, time = rig(tmp_path)
        # a quick session in another car, a slow one in this car, then the session looked at
        for first_id, per_lap, car in ((1000, 540, 3352), (20_000, 660, 3221), (40_000, 600, 3221)):
            await server.cmd_new({"cmd": "new", "ip": "192.0.2.1", "minutes": 10})
            await send(packets([(0, None, 5)], first_id=first_id, car_code=car))
            await server.cmd_track({"cmd": "track", "track_id": track})
            await send(circuit(1, None, per_lap, first_id + 1000, laps=3, part=1.01, car_code=car))
            await server.cmd_end({"cmd": "end"})
        await server.cmd_review({"cmd": "review", "session_id": 3})
        return said_of(said, "review")[-1]

    review = asyncio.run(scenario())
    others = review["others"]
    # this car's laps first though they are the slower, then the other car's
    assert [(o["session"], o["same_car"]) for o in others] == [(2, True)] * 2 + [(1, False)] * 2
    assert others[0]["duration_ms"] > others[2]["duration_ms"]
    assert others[2]["car"] != review["session"]["car"] and others[2]["car"]


def test_a_session_is_summed_up_in_figures_overall_and_for_each_run_on_a_set_of_tyres():
    from types import SimpleNamespace
    from gt7endurance.calc import pace as pace_calc
    from gt7endurance.tracking.review import figures

    def lap(lap_id, run, number, ms, fuel, kind=pace_calc.NORMAL, excluded=False):
        return (SimpleNamespace(id=lap_id, run=run, lap_number=number, duration_ms=ms, fuel_level=fuel,
                                excluded=excluded, barred=False), SimpleNamespace(kind=kind))

    sets = [SimpleNamespace(id=1, run=1, from_lap=1, compound="RS"),
            SimpleNamespace(id=2, run=1, from_lap=4, compound="RH"),
            SimpleNamespace(id=3, run=2, from_lap=1, compound="RH")]
    laps = [lap(1, 1, 1, 80_000, 97.0, kind="start"), lap(2, 1, 2, 75_000, 94.6), lap(3, 1, 3, 75_600, 92.2),
            # a stop: fuel went in, so this lap has no figure for what it used
            lap(4, 1, 4, 99_000, 99.0, kind="pit"), lap(5, 1, 5, 76_200, 96.5), lap(6, 1, 6, 76_000, 94.1),
            # another run: its first lap has no lap before it to measure from
            lap(7, 2, 1, 77_000, 80.0, kind="out"), lap(8, 2, 2, 75_300, 77.5, excluded=True)]
    found = figures(laps, sets)
    assert found["drive_ms"] == 634_100 and found["counted"] == 4
    assert found["average_ms"] == 75_700 and found["spread_ms"] == 458
    # 75.0, 75.6 and the 75.75 limit: two of the four within a hundredth of the best
    assert found["within_1pct"] == 2
    assert found["fuel_per_lap"] == pytest.approx((2.4 + 2.4 + 2.5 + 2.4) / 4, abs=0.001)
    first, second, third = found["stints"]
    assert (first["run"], first["compound"], first["from_lap"], first["to_lap"], first["counted"]) == (1, "RS", 1, 3, 2)
    assert (first["best_ms"], first["average_ms"], first["fuel_per_lap"]) == (75_000, 75_300, 2.4)
    assert [one["ms"] for one in first["laps"]] == [80_000, 75_000, 75_600]
    assert [one["counts"] for one in first["laps"]] == [False, True, True]
    assert (second["compound"], second["from_lap"], second["to_lap"], second["best_ms"]) == ("RH", 4, 6, 76_000)
    assert second["laps"][0]["fuel"] is None and second["fuel_per_lap"] == pytest.approx(2.45, abs=0.001)
    # nothing in the second run counts: it is listed, with no best or average made up for it
    assert (third["run"], third["counted"], third["best_ms"], third["average_ms"], third["fuel_per_lap"]) == (2, 0, None, None, None)
    # a session with nothing that counts
    assert figures(laps[:1], sets)["spread_ms"] is None and figures([], [])["stints"] == []


def test_a_race_is_estimated_from_a_sessions_average_lap_and_fuel_a_lap(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
        await send(packets([(0, None, 5)], total_laps=6, car_code=3221))
        driven = circuit(1, None, 600, 1005, laps=6, part=1.01, total_laps=6)
        # 2.5 l down with each lap
        for lap in range(7):
            await send(remade(driven[lap * 600:(lap + 1) * 600], fuel_level=90.0 - 2.5 * lap))
        await server.cmd_end({"cmd": "end"})
        await server.cmd_review({"cmd": "review", "session_id": 1})
        await server.cmd_race_estimate({"cmd": "race_estimate", "session_id": 1, "minutes": 1, "id": 4})
        await server.cmd_race_estimate({"cmd": "race_estimate", "session_id": 1, "laps": 20})
        for wrong in ({}, {"minutes": 1, "laps": 3}, {"minutes": 0}, {"minutes": 2000}, {"laps": 0}):
            with pytest.raises(ValueError):
                await server.cmd_race_estimate({"cmd": "race_estimate", "session_id": 1, **wrong})
        # a session with one lap, which is the start and no measure of a lap
        await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
        await send(packets([(0, None, 5)], total_laps=3, car_code=3221, first_id=20_000))
        await send(circuit(1, None, 600, 20_005, laps=1, part=1.01, total_laps=3))
        await server.cmd_end({"cmd": "end"})
        with pytest.raises(ValueError, match="no lap that counts"):
            await server.cmd_race_estimate({"cmd": "race_estimate", "session_id": 2, "laps": 5})
        return said_of(said, "review")[-1]["figures"], said_of(said, "race_estimate")

    figures, (timed, by_laps) = asyncio.run(scenario())
    # six laps; the first is the start, and each of the five after it used 2.5 l
    assert (figures["counted"], figures["average_ms"], figures["fuel_per_lap"], figures["fuel_laps"]) == (5, 10_010, 2.5, 5)
    # a minute at 10.01 s: five laps done in 50.05 s and a sixth under way
    assert (timed["id"], timed["session_id"], timed["race_ms"], timed["race_laps"]) == (4, 1, 60_000, None)
    assert (timed["pace_ms"], timed["per_lap"], timed["counted"], timed["fuel_laps"]) == (10_010, 2.5, 5, 5)
    assert (timed["laps"], timed["fuel"], timed["fuel_one_more"]) == (6, 15.0, 17.5)
    # six done before the minute is up, and a seventh begun: an average under ten seconds
    assert timed["one_more_at_ms"] == 9_999
    assert (by_laps["laps"], by_laps["fuel"], by_laps["fuel_one_more"], by_laps["one_more_at_ms"]) == (20, 50.0, None, None)


def test_what_has_been_driven_is_added_up_across_sessions_by_track_and_car(tmp_path):
    async def scenario():
        server, said, send, time = rig(tmp_path)

        async def race(first_id, packets_a_lap, laps, fuel_from, **fields):
            await server.cmd_new({"cmd": "new", "ip": "192.0.2.1"})
            await send(packets([(0, None, 5)], total_laps=laps, first_id=first_id, **fields))
            driven = circuit(1, None, packets_a_lap, first_id + 5, laps=laps, part=1.01, total_laps=laps, **fields)
            for lap in range(laps + 1):
                await send(remade(driven[lap * packets_a_lap:(lap + 1) * packets_a_lap],
                                  fuel_level=fuel_from - 2.0 * lap))
            await server.cmd_end({"cmd": "end"})

        # the same car at the same place twice, the second time quicker; then another car
        await race(1000, 600, 4, 90.0, car_code=3221)
        first_ended = time.wall_ms()
        time.advance_ms(3 * 86_400_000)
        await race(50_000, 540, 3, 60.0, car_code=3221)
        await race(90_000, 660, 3, 70.0, car_code=954)
        store = server.store
        for session_id in (1, 2, 3):
            store.set_track(session_id, 7, "Somewhere", {})
        await server.cmd_across({"cmd": "across", "id": 3})
        await server.cmd_across({"cmd": "across", "days": 1})
        with pytest.raises(ValueError):
            await server.cmd_across({"cmd": "across", "days": 0})
        return said_of(said, "across"), first_ended

    (everything, lately), first_ended = asyncio.run(scenario())
    assert (everything["id"], everything["days"], everything["since_wall_ms"]) == (3, None, None)
    assert everything["totals"] == {"sessions": 3, "laps": 10, "counted": 7, "no_track": 0,
                                    "drive_ms": 4 * 10_010 + 3 * 9_009 + 3 * 11_011}
    # newest first: the other car was driven last
    other, same = everything["places"]
    assert (other["sessions"], other["laps"], other["counted"], other["best_ms"], other["best_session"]) == (1, 3, 2, 11_011, 3)
    assert (same["track"], same["sessions"], same["laps"], same["counted"]) == ("Somewhere", 2, 7, 5)
    # the best is the second session's, and the average is over the laps that count in both
    assert (same["best_ms"], same["best_session"], same["best_compound"]) == (9_009, 2, None)
    assert same["average_ms"] == round((3 * 10_010 + 2 * 9_009) / 5)
    assert (same["fuel_per_lap"], same["fuel_laps"]) == (2.0, 5)
    # the last day holds the two sessions after the three days went by
    assert lately["days"] == 1 and lately["since_wall_ms"] > first_ended
    assert (lately["totals"]["sessions"], lately["totals"]["laps"]) == (2, 6)
    assert [(place["sessions"], place["best_ms"]) for place in lately["places"]] == [(1, 11_011), (1, 9_009)]
